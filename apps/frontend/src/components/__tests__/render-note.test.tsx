import { render, screen } from "@testing-library/react";
import { RENDER_NOTES, RenderNote, type RenderStatus } from "../render-note";

describe("RenderNote", () => {
  it("renders nothing for plain HTML pages", () => {
    const { container } = render(<RenderNote status={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it.each(Object.keys(RENDER_NOTES) as RenderStatus[])("explains %s in words", (status) => {
    render(<RenderNote status={status} />);
    const note = screen.getByTestId("render-note");
    expect(note).toHaveAttribute("data-render-status", status);
    expect(note).toHaveTextContent(RENDER_NOTES[status].text);
  });

  it("never offers a bypass for blocked renders", () => {
    expect(RENDER_NOTES.render_blocked.text).toMatch(/don't bypass/);
    expect(RENDER_NOTES.render_blocked.tone).toBe("danger");
  });
});
