// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import contract from "../../../../config/contracts/daily_brief_payload.json";
import type { DailyBriefPayload } from "../../api/types";
import { StructuredBrief } from "../DailyBriefPage";
import { AlertDigestSection } from "./AlertDigestSection";
import { OtherChannelsNote } from "./OtherChannelsNote";

afterEach(cleanup);

describe("AlertDigestSection", () => {
  it("renders counts including zero, events with japan badge, article count, and overflow", () => {
    render(
      <AlertDigestSection
        digest={{
          counts: { alert: 3, vuln: 0, japan_watch: 2 },
          events: [
            { event_id: "ev-1", headline: "国内インフラ向け侵入", articles: 3, is_japan: true },
            { event_id: "ev-2", headline: "境界機器のゼロデイ悪用", articles: 1, is_japan: false },
          ],
          event_total: 5,
        }}
      />,
    );

    expect(screen.getByText("速報で配信")).toBeTruthy();
    expect(screen.getByText("alert 3 件 · vuln 0 件 · 日本関連の注視 2 件")).toBeTruthy();
    expect(screen.getByText("alert で配信した主な事案")).toBeTruthy();
    expect(screen.getByText("日本")).toBeTruthy();
    expect(screen.getByText(/国内インフラ向け侵入/)).toBeTruthy();
    expect(screen.getByText("(alert 3 件)")).toBeTruthy();
    expect(screen.getByText("境界機器のゼロデイ悪用")).toBeTruthy();
    expect(screen.getByText("他 3 事象")).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
  });
});

describe("OtherChannelsNote", () => {
  it("renders when any count is positive and hides when all zero", () => {
    const { rerender, container } = render(
      <OtherChannelsNote counts={{ alert: 0, japan_watch: 0 }} />,
    );
    expect(container.textContent).toBe("");

    rerender(<OtherChannelsNote counts={{ alert: 2, japan_watch: 1 }} />);
    expect(screen.getByText("別のチャンネル: alert 2 件・日本関連の注視 1 件")).toBeTruthy();
  });
});

describe("StructuredBrief contract", () => {
  it("renders alert digest from contract keys", () => {
    expect(contract.keys).toContain("alert_digest");
    expect(contract.keys).toContain("other_channels");
    const payload: DailyBriefPayload = {
      pir_brief: null,
      high_threats: null,
      synthesis: null,
      pir: [],
      other_channels: { alert: 1, japan_watch: 0 },
      alert_digest: {
        counts: { alert: 1, vuln: 2, japan_watch: 0 },
        events: [{ event_id: "ev-9", headline: "契約テスト事案", articles: 2, is_japan: false }],
        event_total: 1,
      },
    };
    expect(Object.keys(payload).sort()).toEqual([...contract.keys].sort());
    render(<StructuredBrief payload={payload} />);
    expect(screen.getByText("速報で配信")).toBeTruthy();
    expect(screen.getByText(/契約テスト事案/)).toBeTruthy();
    // alert_digest があるときは OtherChannelsNote に落ちない
    expect(screen.queryByText(/別のチャンネル:/)).toBeNull();
  });
});
