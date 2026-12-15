export type GameState =
  | "LOADING"
  | "SHUFFLING"
  | "CUTSLIDER"
  | "SHIFTING_THE_STACKS"
  | "BURNING_CARDS"
  | "BETTING"
  | "INIT_GAME"
  | "MAIN_STAND"
  | "OUT_OF_TOKENS"
  | "RESTART_GAME"
  | "ERROR"
  | "RELOADING"
  | "FORGOT_PASSWORD"
  | "CONFLICT";

export type LoginPayload = {
  identifier: string;
  password: string;
};

export type RegisterPayload = {
  email: string;
  username: string;
  password: string;
};

export interface GameStateData {
  currentGameState: GameState;
  player: PlayerData;
  banker: BankerData;
  winner: number;
  is_player_third_card: boolean;
  is_banker_third_card: boolean;
  deck_len: number;
  tokens: number;
  bets: BetMap;
  target_phase: GameState | null;
  pre_phase: GameState | null;
  final_phase: GameState | null;
  first_card: [string, number] | null;
  round_result: RoundResultUnit;
  history?: HistoryUnit[];
  conflict_data?: ConflictDetails;
  username?: string;
}

export interface PlayerData {
  hand: string[];
  sum_2: number;
  sum_3: number;
}

export interface BankerData {
  hand: string[];
  sum_2: number;
  sum_3: number;
}

export interface ApiResponse {
  status: string;
  message?: string;
  current_tokens: number;
  is_guest: boolean;
  game_state: GameStateData; // Csak a játék adatai
  history?: HistoryUnit[]; // Teljesen külön, opcionális egység!
  game_state_hint: string;
  conflict_data?: ConflictDetails;
  username?: string;
  client_id?: string;
}

export interface ConflictDetails {
  existing_user: {
    balance: number;
    updated_at?: string;
  };
  current_session: {
    balance: number;
  };
  target_user_id: string;
}

export interface HistoryUnit {
  coord: string; // koordináta
  w: number; // winner
  n?: boolean; // is_natural
  d?: boolean; // is_dragon
  p?: boolean; // is_panda
  t?: number; // tie_count
  bp?: boolean; // is_b_pair
  pp?: boolean; // is_p_pair
}

export interface RoundResultUnit {
  winner: number;
  is_natural?: boolean; // "is_natural"
  is_dragon?: boolean; // "is_dragon"
  is_panda?: boolean; // "is_panda"
  is_p_pair?: boolean; // "is_p_pair"
  is_b_pair?: boolean; // "is_b_pair"
  is_perfect_p_pair?: boolean;
  is_perfect_b_pair?: boolean;
}

export type GameStateForClient = {
  deck_len: number;
  target_phase: GameState | null;
};

export type SessionInitResponse = {
  status: "success";
  message: string;
  user_id: string;
  client_id: string;
  tokens: number;
  game_state: GameStateForClient;
  game_state_hint: "USER_SESSION_INITIALIZED";
  total_initial_cards: number;
};

export type ErrorResponse = {
  message?: string; // Az üzenet opcionális, ha a backend nem mindig küld ilyet
  code?: string | number;
  error?: string; // Lehet, hogy a backend küld hibakódot is
  details?: string | object; // További részletek
};

export type GameStateMachineHookResult = {
  gameState: GameStateData;
  currentGameState: GameState;
  roadmapMap: Record<string, HistoryUnit[]>;
  handleSkipAuth: () => Promise<void>;
  handleLogin: (
    identifier: string,
    password: string,
  ) => Promise<{ status: string } | void>;
  handleRegister: (
    email: string,
    username: string,
    password: string,
  ) => Promise<{ status: string } | void>;
  handleUpdateUsername: (
    username: string,
  ) => Promise<{ status: string } | void>;
  handleConflict: (
    version_new: boolean,
    target_user_id: string,
  ) => Promise<{ status: string } | void>;
  handleCloseNewPassCase: () => void;
  handleForgotPassword: (
    identifier: string,
  ) => Promise<{ status: string } | void>;
  handleForgotPasswordSubmit: (
    token: string,
    password: string,
  ) => Promise<{ status: string } | void>;
  transitionToState: (
    newState: GameState,
    newData?: Partial<GameStateData>,
  ) => void;
  handlePlaceBet: (
    amount: number,
    selectedBetType: BetTypeValue,
  ) => Promise<void>;
  handleRetakeBet: (selectedBetType: BetTypeValue) => void;
  handleShoeCut: (amount: number) => Promise<void>;
  handleShiftingFirstPhaseEnd: () => void;
  handleStartGame: () => Promise<void>;
  initDeckLen: number | null;
  isWFSR: boolean;
  isGuest: boolean;
  tokens: number;
};

export const states = [
  "", // 0: NONE (üres vagy kör folyamatban)
  "Natural Player Won!", // 1: NATURAL_PLAYER_WON
  "Natural Banker Won!", // 2: NATURAL_BANKER_WON
  "Natural Tie!", // 3: NATURAL_TIE
  "Player Won!", // 4: PLAYER_WON
  "Banker Won!", // 5: BANKER_WON
  "Tie!", // 6: TIE
];

export const sideStates: Record<number, string> = {
  3: "PLAYER PANDA 8", // BetType.PANDA.value = 3
  4: "BANKER DRAGON 7", // BetType.DRAGON.value = 4
  5: "PLAYER PAIR",
  6: "BANKER PAIR",
};

export type BetTypeValue = (typeof BetTypes)[keyof typeof BetTypes];

export const BetTypes = {
  NONE: 0,
  PLAYER: 1,
  BANKER: 2,
  TIE: 3,
  PANDA: 4,
  DRAGON: 5,
  P_PAIR: 6,
  B_PAIR: 7,
};

export type BetKey =
  | "PLAYER"
  | "BANKER"
  | "TIE"
  | "PANDA"
  | "DRAGON"
  | "P_PAIR"
  | "B_PAIR"
  | "TOTAL";

export interface BetMap {
  PLAYER: number;
  BANKER: number;
  TIE: number;
  PANDA: number;
  DRAGON: number;
  P_PAIR: number;
  B_PAIR: number;
  TOTAL: number;
  [key: string]: number | undefined;
}
