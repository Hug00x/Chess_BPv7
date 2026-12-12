/** Tabuleiro a partir do FEN e jogadas a partir da lista UCI legal enviada pelo backend. */

import type { Color } from "../api/types";

export type PieceCode = `${"w" | "b"}${"K" | "Q" | "R" | "B" | "N" | "P"}`;

export const FILES = "abcdefgh";
const BOARD_SIZE = 8;
const UCI_SQUARE_LENGTH = 2;
const UCI_PROMOTION_INDEX = 4;
const FEN_EMPTY_RUN = /^[1-8]$/;

export function squareName(file: number, rank: number): string {
  return `${FILES[file]}${rank + 1}`;
}

export function squareCoords(square: string): { file: number; rank: number } {
  return { file: FILES.indexOf(square[0] ?? ""), rank: Number(square[1]) - 1 };
}

/** a1 é escura: (coluna + linha) par -> escura. */
export function isLightSquare(square: string): boolean {
  const { file, rank } = squareCoords(square);
  return (file + rank) % 2 === 1;
}

/** Casas pela ordem de leitura do ecrã (canto superior esquerdo primeiro). */
export function screenOrder(orientation: Color): string[] {
  const squares: string[] = [];
  for (let row = 0; row < BOARD_SIZE; row += 1) {
    for (let column = 0; column < BOARD_SIZE; column += 1) {
      const rank = orientation === "white" ? BOARD_SIZE - 1 - row : row;
      const file = orientation === "white" ? column : BOARD_SIZE - 1 - column;
      squares.push(squareName(file, rank));
    }
  }
  return squares;
}

/** Peças do campo de posição do FEN, indexadas pelo nome da casa. */
export function parsePlacement(fen: string): Map<string, PieceCode> {
  const pieces = new Map<string, PieceCode>();
  const placement = fen.split(" ")[0] ?? "";
  placement.split("/").forEach((row, index) => {
    const rank = BOARD_SIZE - 1 - index;
    let file = 0;
    for (const symbol of row) {
      if (FEN_EMPTY_RUN.test(symbol)) {
        file += Number(symbol);
        continue;
      }
      const color = symbol === symbol.toUpperCase() ? "w" : "b";
      pieces.set(squareName(file, rank), `${color}${symbol.toUpperCase()}` as PieceCode);
      file += 1;
    }
  });
  return pieces;
}

export function pieceColor(piece: PieceCode): Color {
  return piece.startsWith("w") ? "white" : "black";
}

export function uciFrom(uci: string): string {
  return uci.slice(0, UCI_SQUARE_LENGTH);
}

export function uciTo(uci: string): string {
  return uci.slice(UCI_SQUARE_LENGTH, UCI_PROMOTION_INDEX);
}

/** Destinos legais de uma casa (uma entrada por casa, mesmo com promoção). */
export function targetsFrom(legalMoves: string[], from: string): string[] {
  return [...new Set(legalMoves.filter((uci) => uciFrom(uci) === from).map(uciTo))];
}

export function needsPromotion(legalMoves: string[], from: string, to: string): boolean {
  return legalMoves.some(
    (uci) => uciFrom(uci) === from && uciTo(uci) === to && uci.length > UCI_PROMOTION_INDEX,
  );
}

const CASTLING_ROOK: Record<string, { from: string; to: string }> = {
  e1g1: { from: "h1", to: "f1" },
  e1c1: { from: "a1", to: "d1" },
  e8g8: { from: "h8", to: "f8" },
  e8c8: { from: "a8", to: "d8" },
};

/** No roque a torre também se move; o SAN distingue-o de um rei que anda duas casas. */
export function castlingRook(uci: string, san: string): { from: string; to: string } | null {
  return san.startsWith("O-O") ? (CASTLING_ROOK[uci.slice(0, UCI_PROMOTION_INDEX)] ?? null) : null;
}
