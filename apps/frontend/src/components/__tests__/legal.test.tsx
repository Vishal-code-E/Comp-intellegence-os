import { render, screen } from "@testing-library/react";

vi.mock("@/components/marketing/site-header", () => ({ SiteHeader: () => null })); // needs the session query

const VALUES = {
  NEXT_PUBLIC_LEGAL_ENTITY: "Compeior Ltd", NEXT_PUBLIC_LEGAL_ADDRESS: "1 Main Street", NEXT_PUBLIC_LEGAL_JURISDICTION: "Ireland",
  NEXT_PUBLIC_SUPPORT_EMAIL: "help@compeior.example", NEXT_PUBLIC_LEGAL_EFFECTIVE_DATE: "1 January 2027",
};

async function load(env: Partial<typeof VALUES>) {
  vi.resetModules();
  for (const name of Object.keys(VALUES)) vi.stubEnv(name, env[name as keyof typeof VALUES] ?? "");
  const pages = await Promise.all([
    import("@/app/(marketing)/terms/page"), import("@/app/(marketing)/privacy/page"), import("@/app/(marketing)/refunds/page"),
  ]);
  return pages;
}

afterEach(() => vi.unstubAllEnvs());

describe("legal pages", () => {
  it("are marked as drafts, and kept out of search, until every company detail is set", async () => {
    for (const { default: Page, metadata } of await load({ ...VALUES, NEXT_PUBLIC_LEGAL_EFFECTIVE_DATE: "" })) {
      const { container, unmount } = render(<Page />);
      expect(container.querySelector("[data-legal-draft]")).toHaveTextContent("Draft, not in force.");
      expect(metadata.robots).toEqual({ index: false });
      unmount();
    }
  });

  it("name the company and the support address once they are", async () => {
    for (const { default: Page, metadata } of await load(VALUES)) {
      const { container, unmount } = render(<Page />);
      expect(container.querySelector("[data-legal-draft]")).toBeNull();
      expect(container).toHaveTextContent("Compeior Ltd, 1 Main Street");
      expect(container).not.toHaveTextContent("[");
      expect(screen.getAllByRole("link", { name: "help@compeior.example" })[0]).toHaveAttribute("href", "mailto:help@compeior.example");
      expect(metadata.robots).toEqual({ index: true });
      unmount();
    }
  });
});
