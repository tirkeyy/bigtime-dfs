
import type { NextApiRequest, NextApiResponse } from "next";

export default async function handler(_req: NextApiRequest, res: NextApiResponse) {
  const upstream = "http://api:8000/slate";
  const r = await fetch(upstream);
  const data = await r.json();
  res.status(r.status).json(data);
}
