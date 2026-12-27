// 画面の能力 (4 区分: full / viewer / anonymous / static) の SSoT (M7)。
// 呼び手は read_only を直接見ず、この hook の canWrite / canRunJobs / canUseServer / canSeeOpsPages を使う。

import { useRuntimeFlags, type RuntimeFlags } from "./useRuntimeFlags";

export type UiMode = "full" | "viewer" | "anonymous" | "static";

export interface Capability {
  mode: UiMode;
  canWrite: boolean;
  canRunJobs: boolean;
  canUseServer: boolean;
  canSeeOpsPages: boolean;
}

export function capabilityOf(flags: RuntimeFlags): Capability {
  if (flags.static) {
    return {
      mode: "static",
      canWrite: false,
      canRunJobs: false,
      canUseServer: false,
      canSeeOpsPages: false,
    };
  }
  if (!flags.read_only) {
    return {
      mode: "full",
      canWrite: true,
      canRunJobs: true,
      canUseServer: true,
      canSeeOpsPages: true,
    };
  }
  if (flags.authenticated) {
    return {
      mode: "viewer",
      canWrite: false,
      canRunJobs: true,
      canUseServer: true,
      canSeeOpsPages: true,
    };
  }
  return {
    mode: "anonymous",
    canWrite: false,
    canRunJobs: false,
    canUseServer: false,
    canSeeOpsPages: false,
  };
}

export function useCapability(): Capability {
  return capabilityOf(useRuntimeFlags());
}
