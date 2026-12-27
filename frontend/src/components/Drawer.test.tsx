import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Drawer } from "./Drawer";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("Drawer", () => {
  it("grabber をスクロール領域の外に置き、幅・角丸を mobileGutter に合わせる", () => {
    render(
      <Drawer isOpen onClose={() => {}} title="記事プレビュー" mobileGutter swipeToClose>
        <p>本文テキスト</p>
      </Drawer>,
    );

    const dialog = screen.getByRole("dialog", { name: "記事プレビュー" });
    const panel = dialog.querySelector("[data-drawer-phase]") as HTMLElement;
    const grabber = panel.querySelector("[data-drawer-grabber]") as HTMLElement;
    const scrollArea = panel.querySelector("[data-drawer-scroll]") as HTMLElement;

    expect(panel.className).toContain("overflow-hidden");
    expect(panel.className).toContain("w-[calc(100%-12px)]");
    expect(panel.className).toContain("rounded-l-xl");
    expect(grabber.parentElement).toBe(panel);
    expect(scrollArea.contains(grabber)).toBe(false);
    expect(scrollArea.className).toContain("overflow-y-auto");
  });

  it("閉じる時は直前の内容を保ったまま closing アニメーション後にアンマウントする", () => {
    vi.useFakeTimers();
    const { rerender } = render(
      <Drawer isOpen onClose={() => {}} title="記事プレビュー" mobileGutter>
        <p>表示中の記事</p>
      </Drawer>,
    );

    rerender(
      <Drawer isOpen={false} onClose={() => {}} title="記事プレビュー" mobileGutter>
        {null}
      </Drawer>,
    );

    expect(screen.getByText("表示中の記事")).toBeTruthy();
    const panel = screen.getByRole("dialog").querySelector("[data-drawer-phase]") as HTMLElement;
    expect(panel.getAttribute("data-drawer-phase")).toBe("closing");
    expect(panel.style.transform).toBe("translateX(100%)");

    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("closing 中に再度開くとタイマーを取り消して開いたまま維持する", () => {
    vi.useFakeTimers();
    const { rerender } = render(
      <Drawer isOpen onClose={() => {}} title="記事 A">
        <p>内容 A</p>
      </Drawer>,
    );

    rerender(
      <Drawer isOpen={false} onClose={() => {}} title="記事 A">
        {null}
      </Drawer>,
    );
    rerender(
      <Drawer isOpen onClose={() => {}} title="記事 B">
        <p>内容 B</p>
      </Drawer>,
    );

    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(screen.getByRole("dialog", { name: "記事 B" })).toBeTruthy();
    expect(screen.getByText("内容 B")).toBeTruthy();
  });

  it("スワイプで閾値を超えると px 単位の同一ターゲットで slide-out を開始し closing 中も上書きしない", () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <Drawer isOpen onClose={onClose} title="記事" mobileGutter swipeToClose>
        <p>本文</p>
      </Drawer>,
    );

    const dialog = screen.getByRole("dialog");
    const panel = dialog.querySelector("[data-drawer-phase]") as HTMLElement;
    const backdrop = dialog.firstElementChild as HTMLElement;
    Object.defineProperty(panel, "getBoundingClientRect", {
      value: () => ({ width: 300, height: 600, top: 0, left: 12, right: 312, bottom: 600 }),
    });

    fireEvent.touchStart(panel, { touches: [{ clientX: 50, clientY: 200 }] });
    fireEvent.touchMove(panel, { touches: [{ clientX: 170, clientY: 202 }] });
    expect(panel.style.transform).toBe("translateX(120px)");
    expect(backdrop.style.opacity).toBe("0.6");

    fireEvent.touchEnd(panel, { touches: [] });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(panel.style.transform).toBe("translateX(300px)");
    expect(panel.style.transition).toContain("cubic-bezier(0.32, 0.72, 0, 1)");
    expect(backdrop.style.opacity).toBe("0");

    // 親が isOpen=false に切り替えても px ターゲットを維持し、% に書き換えて飛ばさない
    rerender(
      <Drawer isOpen={false} onClose={onClose} title="記事" mobileGutter swipeToClose>
        {null}
      </Drawer>,
    );
    expect(panel.getAttribute("data-drawer-phase")).toBe("closing");
    expect(panel.style.transform).toBe("translateX(300px)");
  });
});
