import { callComi } from "../../../lib/comi";

export async function POST(req: Request) {
  const { input } = await req.json();
  return callComi("/v1/analyze", { input });
}
