import { useLayoutEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import type { Color } from "../../api/types";
import {
  castlingRook,
  FILES,
  isLightSquare,
  needsPromotion,
  parsePlacement,
  pieceColor,
  screenOrder,
  squareCoords,
  targetsFrom,
  type PieceCode,
} from "../../domain/board";
import { PIECE_IMAGE, pieceLabel } from "./pieces";
import { PromotionPicker } from "./PromotionPicker";
import "./board.css";

export interface LastMove {
  seq: number;
  uci: string;
  san: string;
  from: string;
  to: string;
}

interface BoardProps {
  fen: string;
  orientation: Color;
  /** Jogadas legais do jogador local; vazio quando não pode jogar. */
  legalMoves: string[];
  lastMove: LastMove | null;
  /** A última jogada é local e ainda não tem ACK. */
  lastMovePending: boolean;
  checkSquare: string | null;
  onMove: (uci: string) => void;
}

const MOVE_ANIMATION_MS = 320;
const DRAG_THRESHOLD_PX = 4;
const EASE_ARRIVE = "cubic-bezier(0.16, 1, 0.3, 1)";

interface Drag {
  from: string;
  piece: PieceCode;
  pointerId: number;
  startX: number;
  startY: number;
  x: number;
  y: number;
  moved: boolean;
}

export function Board({
  fen,
  orientation,
  legalMoves,
  lastMove,
  lastMovePending,
  checkSquare,
  onMove,
}: BoardProps) {
  const pieces = useMemo(() => parsePlacement(fen), [fen]);
  const squares = useMemo(() => screenOrder(orientation), [orientation]);
  const [selected, setSelected] = useState<string | null>(null);
  const [promotion, setPromotion] = useState<{ from: string; to: string } | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const squareRefs = useRef(new Map<string, HTMLButtonElement>());
  const animatedSeq = useRef<number | null>(null);
  // Depois de largar uma peça arrastada o browser ainda envia um «click»; ignora-o.
  const suppressClick = useRef(false);

  const interactive = legalMoves.length > 0;
  const targets = useMemo(
    () => (selected ? new Set(targetsFrom(legalMoves, selected)) : new Set<string>()),
    [legalMoves, selected],
  );

  // Uma posição nova invalida a seleção e qualquer promoção em curso.
  useLayoutEffect(() => {
    setSelected(null);
    setPromotion(null);
  }, [fen]);

  // FLIP: a peça já está no destino; anima a partir da casa de origem.
  useLayoutEffect(() => {
    if (!lastMove || animatedSeq.current === lastMove.seq) return;
    const first = animatedSeq.current === null;
    animatedSeq.current = lastMove.seq;
    if (first) return; // sem animação ao abrir a página
    const paths = [{ from: lastMove.from, to: lastMove.to }];
    const rook = castlingRook(lastMove.uci, lastMove.san);
    if (rook) paths.push(rook);
    for (const path of paths) slide(squareRefs.current, path.from, path.to);
  }, [lastMove]);

  const tryMove = (from: string, to: string) => {
    if (needsPromotion(legalMoves, from, to)) {
      setPromotion({ from, to });
      return;
    }
    if (legalMoves.includes(`${from}${to}`)) {
      onMove(`${from}${to}`);
      setSelected(null);
    }
  };

  const ownPieceAt = (square: string) => {
    const piece = pieces.get(square);
    return piece && interactive && targetsFrom(legalMoves, square).length > 0 ? piece : null;
  };

  const handleSquareClick = (square: string) => {
    if (suppressClick.current) {
      suppressClick.current = false;
      return;
    }
    if (!interactive || promotion) return;
    if (selected && targets.has(square)) {
      tryMove(selected, square);
    } else if (ownPieceAt(square)) {
      setSelected(square === selected ? null : square);
    } else {
      setSelected(null);
    }
  };

  const handlePointerDown = (event: PointerEvent<HTMLButtonElement>, square: string) => {
    const piece = ownPieceAt(square);
    if (!piece || event.button !== 0 || promotion) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({
      from: square,
      piece,
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      x: event.clientX,
      y: event.clientY,
      moved: false,
    });
  };

  const handlePointerMove = (event: PointerEvent<HTMLButtonElement>) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    const distance = Math.hypot(event.clientX - drag.startX, event.clientY - drag.startY);
    setDrag({
      ...drag,
      x: event.clientX,
      y: event.clientY,
      moved: drag.moved || distance > DRAG_THRESHOLD_PX,
    });
    if (!drag.moved && distance > DRAG_THRESHOLD_PX) setSelected(drag.from);
  };

  const handlePointerUp = (event: PointerEvent<HTMLButtonElement>) => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    setDrag(null);
    if (!drag.moved) return; // foi um clique: tratado em onClick
    suppressClick.current = true;
    const target = document
      .elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLElement>("[data-square]")?.dataset.square;
    if (target && target !== drag.from) tryMove(drag.from, target);
  };

  return (
    <div className="board-frame">
      <div
        className={`board${interactive ? " is-interactive" : ""}`}
        role="grid"
        aria-label="Tabuleiro de xadrez"
      >
        {squares.map((square, index) => {
          const piece = pieces.get(square);
          const { file, rank } = squareCoords(square);
          const isLastMove = lastMove && (square === lastMove.from || square === lastMove.to);
          const classes = [
            "square",
            isLightSquare(square) ? "is-light" : "is-dark",
            isLastMove ? (lastMovePending ? "is-pending" : "is-last-move") : "",
            square === selected ? "is-selected" : "",
            targets.has(square) ? (piece ? "is-capture-target" : "is-target") : "",
            square === checkSquare ? "is-check" : "",
            drag?.moved && drag.from === square ? "is-drag-origin" : "",
          ];
          const showRank = index % 8 === 0;
          const showFile = index >= 56;
          return (
            <button
              key={square}
              type="button"
              data-square={square}
              className={classes.filter(Boolean).join(" ")}
              ref={(element) => {
                if (element) squareRefs.current.set(square, element);
              }}
              aria-label={`${square}${piece ? `, ${pieceLabel(piece)}` : ""}`}
              aria-pressed={square === selected}
              onClick={() => handleSquareClick(square)}
              onPointerDown={(event) => handlePointerDown(event, square)}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerCancel={() => setDrag(null)}
            >
              {showRank && <span className="coord coord-rank">{rank + 1}</span>}
              {showFile && <span className="coord coord-file">{FILES[file]}</span>}
              {piece && (
                <img
                  className={`piece piece-${pieceColor(piece)}`}
                  src={PIECE_IMAGE[piece]}
                  alt=""
                  draggable={false}
                />
              )}
            </button>
          );
        })}
      </div>
      {drag?.moved && (
        <img
          className="piece-drag"
          src={PIECE_IMAGE[drag.piece]}
          alt=""
          style={{ left: drag.x, top: drag.y }}
        />
      )}
      {promotion && (
        <PromotionPicker
          color={orientation}
          onPick={(piece) => {
            onMove(`${promotion.from}${promotion.to}${piece}`);
            setPromotion(null);
          }}
          onCancel={() => setPromotion(null)}
        />
      )}
    </div>
  );
}

function slide(squares: Map<string, HTMLButtonElement>, from: string, to: string) {
  const origin = squares.get(from);
  const target = squares.get(to);
  const piece = target?.querySelector<HTMLElement>(".piece");
  if (!origin || !target || !piece) return;
  const start = origin.getBoundingClientRect();
  const end = target.getBoundingClientRect();
  const dx = start.left - end.left;
  const dy = start.top - end.top;
  piece.animate(
    [
      { transform: `translate(${dx}px, ${dy}px)`, zIndex: 3 },
      { transform: "translate(0, 0)", zIndex: 3 },
    ],
    { duration: MOVE_ANIMATION_MS, easing: EASE_ARRIVE },
  );
}
