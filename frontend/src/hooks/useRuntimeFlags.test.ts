import { describe, expect, test } from "vitest";

import { shouldHideFullOnly, type RuntimeFlags } from "./useRuntimeFlags";

const f = (o: Partial<RuntimeFlags> = {}): RuntimeFlags => ({
  read_only: false,
  authenticated: false,
  auth_available: false,
  ...o,
});

describe("shouldHideFullOnly", () => {
  test("ローカル (full instance) は隠さない", () => {
    expect(shouldHideFullOnly(f())).toBe(false);
  });

  test("公開面で未認証 (anonymous) のときだけ隠す", () => {
    expect(shouldHideFullOnly(f({ read_only: true, authenticated: false }))).toBe(true);
  });

  test("公開面で認証済み (viewer) は隠さない", () => {
    expect(shouldHideFullOnly(f({ read_only: true, authenticated: true }))).toBe(false);
  });

  test("静的版 (static) では OpsLoginLanding を出さない", () => {
    expect(shouldHideFullOnly(f({ static: true, read_only: true }))).toBe(false);
  });
});
