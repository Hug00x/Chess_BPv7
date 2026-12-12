import type { NodeName } from "../api/types";
import { NODE_LABEL } from "../domain/labels";
import { Icon } from "./Icon";

const ARROW_SIZE = 12;

/** «Terra → Satélite» com uma seta desenhada (o subconjunto latino das fontes não tem «→»). */
export function Route({ from, to }: { from: NodeName | null | undefined; to: NodeName | null | undefined }) {
  return (
    <span className="route">
      {from ? NODE_LABEL[from] : "?"}
      <Icon name="arrow" size={ARROW_SIZE} className="route-arrow" />
      {to ? NODE_LABEL[to] : "?"}
    </span>
  );
}
