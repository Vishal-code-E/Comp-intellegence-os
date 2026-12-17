"use client";
import * as React from "react";
import type { Schemas } from "@/lib/api/client";
import { explainError } from "@/lib/explain";
import { useCreateCompetitor } from "@/lib/queries";
import { Alert } from "../ui/alert";
import { Button } from "../ui/button";
import { Field, Input } from "../ui/input";

export function CompetitorForm({ orgId, onCreated }: { orgId: string; onCreated: (c: Schemas["CompetitorOut"]) => void }) {
  const create = useCreateCompetitor(orgId);
  const [name, setName] = React.useState("");
  const [website, setWebsite] = React.useState("");
  const error = create.error ? explainError(create.error) : null;
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      create.mutate({ name: name.trim(), website: website.trim() || null }, { onSuccess: onCreated });
    }}>
      <Field label="Competitor name" htmlFor="competitor-name">
        <Input id="competitor-name" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Analytics" />
      </Field>
      <Field label="Website (optional)" htmlFor="competitor-website">
        <Input id="competitor-website" type="url" value={website} onChange={(e) => setWebsite(e.target.value)} placeholder="https://acme.example" />
      </Field>
      {error && <Alert tone="danger" title={error.title}>{error.detail}</Alert>}
      <Button type="submit" className="justify-self-start" disabled={!name.trim() || create.isPending}>
        {create.isPending ? "Adding…" : "Add competitor"}
      </Button>
    </form>
  );
}
