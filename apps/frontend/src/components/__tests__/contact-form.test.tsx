import { fireEvent, render, screen } from "@testing-library/react";
import { ContactForm } from "../marketing/contact-form";

const state = { mutate: vi.fn(), reset: vi.fn(), isPending: false, isSuccess: false, error: null as unknown, data: undefined as unknown };
vi.mock("@/lib/queries", () => ({ useContact: () => state }));

describe("ContactForm", () => {
  beforeEach(() => { state.mutate.mockReset(); state.isSuccess = false; state.data = undefined; });

  it("sends trimmed values and blocks short messages", () => {
    render(<ContactForm />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: " Alex " } });
    fireEvent.change(screen.getByLabelText("Work email"), { target: { value: "alex@example.com" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hi" } });
    expect(screen.getByText("Write at least 10 characters.")).toBeInTheDocument();
    fireEvent.submit(screen.getByRole("button", { name: "Send message" }).closest("form")!);
    expect(state.mutate).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "  Tell me about Growth.  " } });
    fireEvent.submit(screen.getByRole("button", { name: "Send message" }).closest("form")!);
    expect(state.mutate).toHaveBeenCalledWith({ name: "Alex", email: "alex@example.com", topic: "product", message: "Tell me about Growth." });
  });

  it("says received, never sent or delivered", () => {
    state.isSuccess = true;
    state.data = { status: "received", reference: "1234567890ab" };
    render(<ContactForm />);
    expect(screen.getByRole("status")).toHaveTextContent("Message received");
    expect(screen.getByRole("status")).not.toHaveTextContent(/delivered|sent to/i);
    expect(screen.getByText("12345678")).toBeInTheDocument();
  });
});
