import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { ErrorScreen } from "../error-screen";

it("explains, offers a retry and reports the error", async () => {
  const send = vi.fn(() => Promise.resolve(new Response(null, { status: 204 })));
  vi.stubGlobal("fetch", send);
  const retry = vi.fn();
  render(<ErrorScreen error={new Error("render failed")} retry={retry} />);
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(retry).toHaveBeenCalledOnce();
  expect(screen.queryByText(/render failed/)).not.toBeInTheDocument();
  expect(send).toHaveBeenCalledOnce();
  vi.unstubAllGlobals();
});
