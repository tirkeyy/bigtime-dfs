
import type { NextApiRequest, NextApiResponse } from "next";

export const config = {
  api: {
    bodyParser: false,
  },
};

export default async function handler(req: NextApiRequest, res: NextApiResponse) {
  const upstream = "http://api:8000/ingest/dk-salaries";
  const r = await fetch(upstream, {
    method: "POST",
    headers: { "Content-Type": req.headers["content-type"] as string },
    body: req as any,
  });
  const data = await r.json();
  res.status(r.status).json(data);
}
