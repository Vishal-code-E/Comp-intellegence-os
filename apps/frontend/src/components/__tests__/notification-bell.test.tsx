import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type * as React from "react";
import { vi } from "vitest";
import { keys } from "@/lib/queries";
import { NotificationBell } from "../shell/notification-bell";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

function withInbox(ui: React.ReactNode, data: unknown) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  qc.setQueryData(keys.inbox("o"), data);
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("NotificationBell", () => {
  it("announces the unread count", () => {
    withInbox(<NotificationBell orgId="o" />, {
      unread: 3,
      items: [{ id: "1", kind: "change", title: "Acme: Pro price up", body: null, link: "/orgs/o/feed/e", created_at: new Date().toISOString(), read: false }],
    });
    expect(screen.getByRole("button", { name: "Notifications, 3 unread" })).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
  });

  it("shows no badge when everything is read", () => {
    withInbox(<NotificationBell orgId="o" />, { unread: 0, items: [] });
    expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
  });
});
