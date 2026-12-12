import { useEffect } from "react";
import type { Color } from "../../api/types";
import type { PieceCode } from "../../domain/board";
import { PIECE_IMAGE, pieceLabel } from "./pieces";

const CHOICES = ["q", "r", "b", "n"] as const;

interface PromotionPickerProps {
  color: Color;
  onPick: (piece: (typeof CHOICES)[number]) => void;
  onCancel: () => void;
}

export function PromotionPicker({ color, onPick, onCancel }: PromotionPickerProps) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  const prefix = color === "white" ? "w" : "b";
  return (
    <div className="promotion" role="dialog" aria-label="Escolher a peça da promoção">
      <p className="promotion-title">Promover a</p>
      <div className="promotion-choices">
        {CHOICES.map((choice) => {
          const piece = `${prefix}${choice.toUpperCase()}` as PieceCode;
          return (
            <button key={choice} type="button" onClick={() => onPick(choice)} autoFocus={choice === "q"}>
              <img src={PIECE_IMAGE[piece]} alt={pieceLabel(piece)} />
            </button>
          );
        })}
      </div>
      <button type="button" className="promotion-cancel" onClick={onCancel}>
        Cancelar
      </button>
    </div>
  );
}
