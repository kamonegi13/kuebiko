import { describe, expect, it } from "vitest";
import { capabilityOf } from "./useCapability";
import { shouldHideFullOnly, type RuntimeFlags } from "./useRuntimeFlags";

const base = (overrides: Partial<RuntimeFlags> = {}): RuntimeFlags => ({
  read_only: false,
  authenticated: false,
  auth_available: false,
  remote_write: false,
  ...overrides,
});

describe("capabilityOf (M7 4-mode matrix)", () => {
  it("static mode disables all write/job/server/ops capabilities", () => {
    const flags = base({ static: true, read_only: true });
    expect(capabilityOf(flags)).toEqual({
      mode: "static",
      canWrite: false,
      canRunJobs: false,
      canUseServer: false,
      canSeeOpsPages: false,
    });
    expect(shouldHideFullOnly(flags)).toBe(false);
  });

  it("full mode enables all capabilities", () => {
    const flags = base({ read_only: false });
    expect(capabilityOf(flags)).toEqual({
      mode: "full",
      canWrite: true,
      canRunJobs: true,
      canUseServer: true,
      canSeeOpsPages: true,
    });
    expect(shouldHideFullOnly(flags)).toBe(false);
  });

  it("viewer mode (readonly + authenticated) allows jobs/server/ops but not writes", () => {
    const flags = base({ read_only: true, authenticated: true });
    expect(capabilityOf(flags)).toEqual({
      mode: "viewer",
      canWrite: false,
      canRunJobs: true,
      canUseServer: true,
      canSeeOpsPages: true,
    });
    expect(shouldHideFullOnly(flags)).toBe(false);
  });

  it("anonymous mode (readonly + unauthenticated) disables everything and hides fullOnly", () => {
    const flags = base({ read_only: true, authenticated: false });
    expect(capabilityOf(flags)).toEqual({
      mode: "anonymous",
      canWrite: false,
      canRunJobs: false,
      canUseServer: false,
      canSeeOpsPages: false,
    });
    expect(shouldHideFullOnly(flags)).toBe(true);
  });
});
