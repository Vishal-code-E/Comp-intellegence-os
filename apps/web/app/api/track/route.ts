import { callComi } from "../../../lib/comi";

export async function POST(req: Request) {
  const { url } = await req.json();
  return callComi("/v1/analyze/track", { url });
}
