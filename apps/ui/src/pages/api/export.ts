
import type { NextApiRequest, NextApiResponse } from "next";

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  const upstream = "http://api:8000/export";
  const r = await fetch(upstream, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req.body ?? {}),
  });
  const text = await r.text();
  res.status(r.status).setHeader("Content-Type", "text/csv; charset=utf-8").send(text);
}
