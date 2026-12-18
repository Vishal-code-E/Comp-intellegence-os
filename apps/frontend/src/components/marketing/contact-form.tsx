"use client";
import { CircleCheck } from "lucide-react";
import * as React from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import type { Schemas } from "@/lib/api/client";
import { explainError } from "@/lib/explain";
import { useContact } from "@/lib/queries";

type Topic = Schemas["ContactIn"]["topic"];
const TOPICS: { value: Topic; label: string }[] = [
  { value: "product", label: "Product question" },
  { value: "sales", label: "Plans and pricing" },
  { value: "billing", label: "Billing" },
  { value: "support", label: "Help with my workspace" },
  { value: "other", label: "Something else" },
];

/** Posts to /v1/contact. The API stores the message for the support team;
 * no email is sent from here, so the confirmation says "received". */
export function ContactForm() {
  const contact = useContact();
  const [form, setForm] = React.useState({ name: "", email: "", topic: "product" as Topic, message: "" });
  const tooShort = form.message.trim().length > 0 && form.message.trim().length < 10;
  const error = contact.error ? explainError(contact.error) : null;

  if (contact.isSuccess) {
    return (
      <div role="status" className="grid gap-3">
        <span aria-hidden className="grid size-12 place-items-center rounded-[13px] bg-[#def6ee] text-[#08674e]"><CircleCheck className="size-6" /></span>
        <h2 className="text-[1.5rem] font-bold tracking-[-0.045em]">Message received</h2>
        <p className="text-steel">Thanks, {form.name.split(" ")[0] || "there"}. We&apos;ll reply to {form.email}.</p>
        <p className="text-[0.86rem] text-steel">Reference <span className="font-bold text-ink">{contact.data.reference.slice(0, 8)}</span></p>
        <Button variant="outline" className="justify-self-start" onClick={() => { contact.reset(); setForm({ ...form, message: "" }); }}>Send another message</Button>
      </div>
    );
  }

  return (
    <form className="grid gap-4" aria-labelledby="contact-title" onSubmit={(e) => {
      e.preventDefault();
      if (tooShort) return;
      contact.mutate({ name: form.name.trim(), email: form.email.trim(), topic: form.topic, message: form.message.trim() });
    }}>
      <h2 id="contact-title" className="text-[1.5rem] font-bold tracking-[-0.045em]">Contact Signalmark</h2>
      <div className="grid gap-4 phone:grid-cols-2">
        <Field label="Name" htmlFor="c-name">
          <Input id="c-name" required maxLength={200} autoComplete="name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </Field>
        <Field label="Work email" htmlFor="c-email">
          <Input id="c-email" type="email" required autoComplete="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
        </Field>
      </div>
      <Field label="What can we help with?" htmlFor="c-topic">
        <Select id="c-topic" value={form.topic} onChange={(e) => setForm({ ...form, topic: e.target.value as Topic })}>
          {TOPICS.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
        </Select>
      </Field>
      <Field label="Message" htmlFor="c-message" error={tooShort ? "Write at least 10 characters." : null}>
        <Textarea id="c-message" required minLength={10} maxLength={5000} rows={4} aria-invalid={tooShort}
          value={form.message} onChange={(e) => setForm({ ...form, message: e.target.value })} placeholder="What would you like to know?" />
      </Field>
      {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
      <Button type="submit" size="hero" disabled={contact.isPending}>{contact.isPending ? "Sending…" : "Send message"}</Button>
    </form>
  );
}
