"use client";
import { ErrorScreen } from "@/components/error-screen";

export default function PageError(props: { error: unknown; retry: () => void }) {
  return <main id="main"><ErrorScreen {...props} /></main>;
}
