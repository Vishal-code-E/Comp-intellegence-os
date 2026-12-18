import { render, screen } from "@testing-library/react";
import { StatusBadge, WATCH_STATES, type WatchState } from "../status-badge";

const SPEC_STATES: WatchState[] = ["baseline_pending", "active", "paused", "blocked", "stale", "failed", "quota_exhausted"];

describe("StatusBadge", () => {
  it.each(SPEC_STATES)("renders %s with a text label, not colour alone", (state) => {
    render(<StatusBadge status={state} />);
    const badge = screen.getByText(WATCH_STATES[state].label);
    expect(badge.closest("[data-state]")).toHaveAttribute("data-state", state);
    expect(badge.closest("[data-state]")).toHaveAttribute("title", WATCH_STATES[state].help);
  });

  it("covers every state in the API contract", () => {
    expect(Object.keys(WATCH_STATES).sort()).toEqual([...SPEC_STATES, "archived"].sort());
  });

  it("gives each state a distinct label", () => {
    const labels = Object.values(WATCH_STATES).map((m) => m.label);
    expect(new Set(labels).size).toBe(labels.length);
  });

  it("uses danger styling for blocked and failed, warning for stale and quota", () => {
    expect(WATCH_STATES.blocked.tone).toBe("danger");
    expect(WATCH_STATES.failed.tone).toBe("danger");
    expect(WATCH_STATES.stale.tone).toBe("warning");
    expect(WATCH_STATES.quota_exhausted.tone).toBe("warning");
  });

  it("explains that blocked sources are never bypassed", () => {
    expect(WATCH_STATES.blocked.help).toMatch(/never bypass/i);
  });

  it("appends the reason to the tooltip", () => {
    render(<StatusBadge status="paused" reason="paused by user" />);
    expect(screen.getByText("Paused").closest("[data-state]")).toHaveAttribute("title", expect.stringContaining("paused by user"));
  });

  it("conveys the state in text, with no icon to announce", () => {
    const { container } = render(<StatusBadge status="active" />);
    expect(container.querySelector("svg")).toBeNull();
    expect(container).toHaveTextContent("Active");
  });
});
