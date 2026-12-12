/** Tipos das respostas do backend (dtn_chess.game.view) e da telemetria do laboratório. */

export type Color = "white" | "black";
export type NodeName = "earth" | "relay" | "moon";

export interface NodeConfig {
  node_name: string;
  local_eid: string;
  remote_eid: string;
  color: Color;
  telemetry_url: string | null;
  test_hooks_enabled: boolean;
}

export interface StoredBundleRef {
  bundle_id: string;
  constraints: string[];
}

export interface BpaStatus {
  sender_connected: boolean;
  receiver_connected: boolean;
  store_reachable: boolean;
  last_error: string | null;
  local_store: StoredBundleRef[];
}

export type GameStatus = "awaiting_peer" | "active" | "finished" | "superseded";
export type DeliveryState = "awaiting_ack" | "acked" | "implicitly_acked";

export interface Game {
  game_id: string;
  status: GameStatus;
  created_ms: number;
  confirmed_ms: number | null;
  initiator: "local" | "remote";
  white_eid: string;
  black_eid: string;
  fen: string;
  last_applied_seq: number;
  turn: Color;
  my_turn: boolean;
  can_move: boolean;
  legal_moves: string[];
  check_square: string | null;
  result: string | null;
  termination: string | null;
}

export interface Transmission {
  bundle_id: string;
  attempt: number;
  reason: string;
  submitted_ms: number;
  creation_ms: number;
  lifetime_ms: number;
  expires_ms: number;
  lifetime_elapsed: boolean;
  payload_bytes: number;
}

export interface Move {
  seq: number;
  move_id: string;
  origin: "local" | "remote";
  player: Color;
  uci: string;
  san: string;
  fen_before: string;
  fen_after: string;
  applied_ms: number;
  applied_from_bundle: string | null;
  delivery_state: DeliveryState | null;
  acked_ms: number | null;
  message_key?: string;
  transmissions?: Transmission[];
}

export interface Pending {
  message_key: string;
  kind: "new_game" | "move";
  reference: string;
  seq: number;
  san: string | null;
  uci: string | null;
  submitted: boolean;
  attempts: number;
  transmissions: Transmission[];
  waiting_ms: number | null;
  ack_timed_out: boolean;
  all_lifetimes_elapsed: boolean;
}

export interface Counters {
  duplicates_detected?: number;
  rejections?: number;
  implicit_acks?: number;
  bundles_submitted?: number;
  bundles_delivered?: number;
}

export interface GameState {
  server_time_ms: number;
  node: NodeConfig;
  bpa: BpaStatus;
  settings: { bundle_lifetime_ms: number; ack_timeout_ms: number };
  game: Game | null;
  moves: Move[];
  pending: Pending[];
  counters: Counters;
}

export interface AppEvent {
  event_id: number;
  ts_ms: number;
  kind: string;
  game_id: string | null;
  reference: string | null;
  bundle_id: string | null;
  detail: Record<string, unknown>;
}

export interface BundleHistoryEntry {
  bundle_id: string;
  direction: "in" | "out";
  message_key: string | null;
  kind: string | null;
  attempt?: number;
  reason: string | null;
  reference?: string | null;
  seq?: number | null;
  decision?: string | null;
  ts_ms: number;
  payload_bytes: number;
  captured: boolean;
}

export interface DecodedField {
  name: string;
  value: unknown;
  display: string;
}

export interface DecodedBlock {
  kind: "primary" | "canonical";
  title: string;
  block_type: number | null;
  block_number: number;
  span: { start: number; end: number };
  flags: string[];
  fields: DecodedField[];
  crc: {
    type: number;
    label: string;
    value_hex: string | null;
    computed_hex: string | null;
    verified: boolean | null;
  };
}

export interface DecodedBundle {
  bundle_id: string;
  size_bytes: number;
  source: string;
  destination: string;
  report_to: string;
  creation_dtn_ms: number;
  creation_sequence: number;
  lifetime_ms: number;
  all_crcs_verified: boolean;
  diagnostic: unknown;
  blocks: DecodedBlock[];
}

export interface Observation {
  /** ``local_store_after_submit``, ``delivered_to_application`` ou ``link:<de>-<para>`` (fio). */
  observation_point: string;
  node_eid: string;
  captured_ms: number;
  size_bytes: number;
  hex: string;
  decoded: DecodedBundle | null;
  error: string | null;
  bytes_origin: string;
  /** Só nas observações do fio: a ligação TCPCLv4 em que os bytes passaram. */
  link?: { from: NodeName | null; to: NodeName | null };
}

export interface WireObservations {
  bundle_id: string;
  observations: Observation[];
}

export interface Inspection {
  bundle_id: string;
  direction: "in" | "out" | null;
  message_key: string | null;
  payload_utf8: string | null;
  observations: Observation[];
}

/* ----- telemetria do laboratório (dtn_chess.telemetry) ----- */

export type ContactState = "open" | "closed" | "partial";
export type ContactPair = "earth-sat" | "sat-moon";

export interface AppMessageSummary {
  type?: string;
  game_id?: string;
  seq?: number;
  move?: string;
  subject?: string;
  move_id?: string | null;
}

export interface LabStoredBundle {
  bundle_id: string;
  constraints: string[];
  first_seen_ms: number;
  source?: string;
  destination?: string;
  creation_ms?: number;
  lifetime_ms?: number;
  expires_ms?: number;
  size_bytes?: number;
  message?: AppMessageSummary | null;
}

export interface LabNode {
  reachable: boolean;
  store: LabStoredBundle[];
}

export interface BpaLogEvent {
  /** Nó do log; nos eventos ``on_wire`` é o nó que enviou (null se o IP for desconhecido). */
  node: NodeName | null;
  ts_ms: number;
  kind: string;
  bundle_id: string | null;
  detail: Record<string, string | number | boolean | null>;
  message?: AppMessageSummary | null;
}

export interface LabSnapshot {
  server_time_ms: number;
  contact_control: boolean;
  /** O tcpdump do satélite está a ser lido (bytes de cada salto disponíveis). */
  capturing: boolean;
  contacts: Partial<Record<ContactPair, ContactState>>;
  contacts_error: string | null;
  nodes: Record<NodeName, LabNode>;
  events: BpaLogEvent[];
}
