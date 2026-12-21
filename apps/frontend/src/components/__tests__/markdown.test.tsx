import { render, screen } from "@testing-library/react";
import { Markdown } from "../assistant/markdown";

describe("assistant Markdown", () => {
  it("renders paragraphs, lists, bold, code and app links", () => {
    const { container } = render(
      <Markdown text={"**Acme** raised a price.\n\n- Pro: `$29` → `$35`\n- See [the change](/orgs/o1/feed/f1)"} />,
    );
    expect(screen.getByText("Acme").tagName).toBe("STRONG");
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(screen.getByText("$35").tagName).toBe("CODE");
    expect(screen.getByRole("link", { name: "the change" })).toHaveAttribute("href", "/orgs/o1/feed/f1");
  });

  it("never renders HTML and drops unsafe links", () => {
    const { container } = render(
      <Markdown text={'<img src=x onerror="alert(1)"> [click](javascript:alert(1)) [proto](//evil.example) [ok](https://acme.com)'} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(screen.queryByRole("link", { name: "click" })).toBeNull();
    expect(screen.queryByRole("link", { name: "proto" })).toBeNull();
    expect(container.textContent).toContain("click");
    expect(container.querySelector('a[href^="javascript"]')).toBeNull();
    const ok = screen.getByRole("link", { name: /ok/ });
    expect(ok).toHaveAttribute("href", "https://acme.com");
    expect(ok).toHaveAttribute("rel", "noreferrer noopener");
  });
});
