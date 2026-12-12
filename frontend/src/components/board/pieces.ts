import bB from "../../assets/pieces/bB.svg";
import bK from "../../assets/pieces/bK.svg";
import bN from "../../assets/pieces/bN.svg";
import bP from "../../assets/pieces/bP.svg";
import bQ from "../../assets/pieces/bQ.svg";
import bR from "../../assets/pieces/bR.svg";
import wB from "../../assets/pieces/wB.svg";
import wK from "../../assets/pieces/wK.svg";
import wN from "../../assets/pieces/wN.svg";
import wP from "../../assets/pieces/wP.svg";
import wQ from "../../assets/pieces/wQ.svg";
import wR from "../../assets/pieces/wR.svg";
import type { PieceCode } from "../../domain/board";

export const PIECE_IMAGE: Record<PieceCode, string> = { wK, wQ, wR, wB, wN, wP, bK, bQ, bR, bB, bN, bP };

const PIECE_NAME: Record<string, string> = {
  K: "rei",
  Q: "dama",
  R: "torre",
  B: "bispo",
  N: "cavalo",
  P: "peão",
};

export function pieceLabel(piece: PieceCode): string {
  const color = piece.startsWith("w") ? "branco" : "preto";
  const name = PIECE_NAME[piece[1] ?? ""] ?? "peça";
  const feminine = name === "dama" || name === "torre";
  return `${name} ${feminine ? color.replace(/o$/, "a") : color}`;
}
