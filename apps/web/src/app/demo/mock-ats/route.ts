import { readFile } from "node:fs/promises";
import { join } from "node:path";

/**
 * Serves the mock ATS form (doc 14) at /demo/mock-ats.
 *
 * Read from seed/ and returned as-is rather than rebuilt as a React page: the
 * assistant has to drive plain HTML with the quirks a real ATS has, and a
 * hand-written file is easier to keep faithful to one.
 *
 * Deliberately public: it is a practice form that submits nowhere, and the
 * assistant opens it in a browser that carries no session.
 */
export async function GET() {
  const path = join(process.cwd(), "..", "..", "seed", "mock-ats", "index.html");
  try {
    const html = await readFile(path, "utf8");
    return new Response(html, {
      status: 200,
      headers: {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return new Response("Mock ATS page not found.", { status: 404 });
  }
}
