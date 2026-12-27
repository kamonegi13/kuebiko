import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { pirApi } from "../../api/pir";
import { useCapability } from "../../hooks/useCapability";
import { SirDefinitionsView } from "./SirDefinitionsView";

vi.mock("../../api/pir", () => ({
  pirApi: {
    list: vi.fn(),
    toggle: vi.fn(),
    approve: vi.fn(),
    delete: vi.fn(),
  },
}));

vi.mock("../../hooks/useCapability", () => ({
  useCapability: vi.fn(),
}));

function renderView() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <SirDefinitionsView />
    </QueryClientProvider>,
  );
}

describe("SirDefinitionsView (AN-08)", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useCapability).mockReturnValue({
      mode: "full",
      canWrite: true,
      canRunJobs: true,
      canUseServer: true,
      canSeeOpsPages: true,
    });
  });

  it("describes SIR-question linkage as evidence overlap rather than direct reference", async () => {
    vi.mocked(pirApi.list).mockResolvedValue({
      version: 4,
      pending_draft_count: 0,
      priorities: [
        {
          id: "pir_overlap",
          title: "重要インフラ侵害",
          description: "desc",
          enabled: true,
          target_importance: "high",
          spotlight_enabled: true,
          match_count_7d: 5,
          match_count_30d: 20,
          last_match_at: "2026-12-27T00:00:00Z",
          approved_by_user: true,
          used_by_questions: ["sit_a", "sit_b"],
        },
        {
          id: "pir_none",
          title: "孤立 SIR",
          description: "desc",
          enabled: true,
          target_importance: "medium",
          spotlight_enabled: false,
          match_count_7d: 0,
          match_count_30d: 1,
          last_match_at: null,
          approved_by_user: true,
          used_by_questions: [],
        },
      ],
    });

    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);

    renderView();

    expect(await screen.findByText("証拠が重なる問い 2 件")).toBeTruthy();
    expect(screen.getByText("証拠が重なる問いはありません")).toBeTruthy();
    expect(screen.queryByText(/参照している問い/)).toBeNull();

    const deleteButtons = screen.getAllByRole("button", { name: /削除/ });
    fireEvent.click(deleteButtons[0]);
    expect(confirmSpy).toHaveBeenCalledWith(
      expect.stringContaining("この SIR に該当する記事を証拠にしている問いが 2 件あります。"),
    );

    confirmSpy.mockRestore();
  });
});
