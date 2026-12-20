/**
 * Build the site's server catalogue from the arsenal's own manifests.
 *
 * Every command, format and example on this site comes from `arsenal index
 * --refresh`, which asks each CLI to describe itself. Hand-copying that list
 * would be wrong within a week; generating it means the page cannot claim a
 * command that does not exist.
 *
 * Run:  npm run content
 *
 * Full mode asks every registered CLI, so it needs a maintainer's workspace
 * (all eight checkouts, or all eight installed on PATH). To refresh only some
 * tools - e.g. from a bare clone with just one published CLI on PATH - pass
 * their slugs; every other entry is kept exactly as committed:
 *
 *   ARSENAL_WORKSPACE=/empty/dir node scripts/generate-content.mjs --only mef
 *
 * In that mode a listed tool that fails to describe itself is still an error.
 */

import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ARSENAL = resolve(HERE, "..", "..");
const WORKSPACE = process.env.ARSENAL_WORKSPACE || resolve(ARSENAL, "..");
const OUT = resolve(HERE, "..", "content", "servers.generated.ts");

/** Editorial copy the manifests cannot know: why a reader should care. */
const EDITORIAL = {
  openalex: {
    slug: "openalex",
    name: "OpenAlex",
    pkg: "openalex-mcp",
    ecosystem: "pypi",
    install: "uvx openalex-mcp",
    tagline: "250M+ scholarly works, open and keyless.",
    blurb:
      "The widest free net to cast first. Works, authors, institutions and journals, with citation counts and h-indexes, and no API key between you and the data.",
    accent: "blue",
    asks: [
      "Find recent papers on graph neural networks, most cited first",
      "What is this researcher's h-index?",
      "Which institutions publish the most on CRISPR?",
    ],
  },
  scopus: {
    slug: "scopus",
    name: "Scopus",
    pkg: "scopus-mcp",
    ecosystem: "pypi",
    install: "uvx scopus-mcp",
    tagline: "Curated Elsevier metadata and citation timelines.",
    blurb:
      "Where OpenAlex stops. Author profiles, year-by-year citation histories and affiliation records, curated by Elsevier. Needs a free API key; some tools also need an institutional token.",
    accent: "red",
    asks: [
      "Give me the full abstract and keywords for this DOI",
      "Show this paper's citations year by year",
      "Find papers on machine learning in medicine since 2020",
    ],
  },
  bcrp: {
    slug: "bcrp",
    name: "BCRP",
    pkg: "bcrp-mcp",
    ecosystem: "pypi",
    install: "uvx bcrp-mcp",
    tagline: "Peru's central bank, updated daily.",
    blurb:
      "Exchange rates, inflation, GDP, reserves and interest rates straight from BCRPData. Fully public — no key, no registration. A built-in catalogue turns a keyword into a series code.",
    accent: "green",
    asks: [
      "How much is the dollar in Peru today?",
      "Plot Peru's GDP over the last ten years",
      "Export FX, inflation and GDP together as one CSV",
    ],
  },
  inei: {
    slug: "inei",
    name: "INEI",
    pkg: "inei-mcp",
    ecosystem: "pypi",
    install: "uvx inei-mcp",
    tagline: "Peru's census, indicators and ubigeo codes.",
    blurb:
      "Census profiles and statistical indicators, plus ubigeo — the geographic key nearly every other Peruvian dataset joins on. Leading zeros preserved, because 01 is not 1.",
    accent: "yellow",
    asks: [
      "List Peru's departments with their codes",
      "What's the census profile for this region?",
      "Find indicators about literacy",
    ],
  },
  mef: {
    slug: "mef",
    name: "MEF",
    pkg: "mef-mcp",
    ecosystem: "npm",
    install: "npx -y mef-mcp",
    tagline: "Peru's public budget and investment projects.",
    blurb:
      "Budget execution for every ministry, region and municipality from Consulta Amigable, public investment projects from Invierte.pe, and the MEF open-data portal. Fully public — no key — and it writes the deliverable as Excel, HTML or Markdown.",
    accent: "yellow",
    asks: [
      "How much did the Ministry of Health spend, and on what?",
      "Which regions execute the least investment?",
      "How is this investment project going?",
    ],
  },
  undata: {
    slug: "undata",
    name: "UNdata",
    pkg: "undata-mcp",
    ecosystem: "pypi",
    install: "uvx undata-mcp",
    tagline: "UN Statistics over SDMX, cross-country.",
    blurb:
      "World development indicators and MDG series when the question spans more than one country. The reference implementation of the shared contract, and the only one that also writes Parquet.",
    accent: "blue",
    asks: [
      "Compare GDP per capita across Peru, Colombia and Brazil",
      "Show progress on the Millennium Development Goals",
      "Which indicators exist about poverty?",
    ],
  },
  consultdn: {
    slug: "consultdn",
    name: "ConsultDN",
    pkg: "consultdn-mcp",
    ecosystem: "npm",
    install: "npx -y consultdn-mcp",
    tagline: "Peruvian identity and company verification.",
    blurb:
      "DNI and RUC lookups against public government registries, plus the official SUNAT exchange rate. Built for batches: hundreds of identifiers, bounded concurrency, one bad row never aborts the run.",
    accent: "green",
    asks: [
      "Who does this DNI belong to?",
      "Give me this company's details by RUC",
      "Verify these 300 identifiers from a list",
    ],
  },
  iadetector: {
    slug: "iadetector",
    name: "IAdetector",
    pkg: "IAdetector.Cli",
    ecosystem: "nuget",
    install: "dnx IAdetector.Cli",
    tagline: "AI-text detection that never leaves your machine.",
    blurb:
      "Seven statistical signals plus two local ONNX models. No external API, no key, and the analysed text is never transmitted — so you can screen an unpublished manuscript without handing it to anyone.",
    accent: "red",
    asks: [
      "Was this text written by an AI?",
      "Screen these 500 documents",
      "Why did it reach that verdict?",
    ],
  },
};

function readIndex() {
  const raw = execFileSync(
    "uv",
    ["run", "--no-project", "python", "-m", "arsenal", "index", "--refresh", "-f", "json"],
    {
      cwd: ARSENAL,
      encoding: "utf8",
      maxBuffer: 32 * 1024 * 1024,
      env: { ...process.env, PYTHONPATH: "src", ARSENAL_WORKSPACE: WORKSPACE, NO_COLOR: "1" },
    },
  );
  return JSON.parse(raw).data.tools;
}

/** Keep only what the page renders — the raw manifests are far larger. */
function shape(entry) {
  const editorial = EDITORIAL[entry.tool];
  if (!editorial) return null;
  const manifest = entry.manifest ?? {};
  const commands = (manifest.commands ?? [])
    .filter((c) => c && c.name)
    .map((c) => ({
      name: c.name,
      summary: (c.summary ?? "").replace(/\s+/g, " ").trim(),
      rowFields: c.row_fields ?? [],
      example: (c.examples ?? [])[0] ?? null,
      network: c.network !== false,
    }));

  return {
    ...editorial,
    version: manifest.version ?? "0.0.0",
    auth: entry.auth ?? "none",
    tags: entry.tags ?? [],
    formats: manifest.formats ?? [],
    api: manifest.source?.api ?? null,
    baseUrl: manifest.source?.base_url ?? null,
    exitCodes: manifest.exit_codes ?? {},
    commandCount: commands.length,
    commands,
  };
}

const ORDER = ["openalex", "scopus", "bcrp", "inei", "mef", "undata", "consultdn", "iadetector"];

/** `--only a,b` or `--only a --only b`: the slugs to refresh; null = all. */
function parseOnly(argv) {
  const picked = [];
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--only") picked.push(...(argv[++i] ?? "").split(","));
    else if (arg.startsWith("--only=")) picked.push(...arg.slice(7).split(","));
    else throw new Error(`Unknown argument: ${arg}`);
  }
  const slugs = picked.map((s) => s.trim()).filter(Boolean);
  const unknown = slugs.filter((s) => !ORDER.includes(s));
  if (unknown.length) throw new Error(`Unknown slug(s): ${unknown.join(", ")}`);
  return slugs.length ? slugs : null;
}

/** The entries currently committed in OUT, keyed by slug. */
function readCommitted() {
  let text;
  try {
    text = readFileSync(OUT, "utf8");
  } catch {
    return new Map();
  }
  const match = text.match(/export const servers: Server\[\] = ([\s\S]*?);\n\nexport const totalCommands/);
  if (!match) throw new Error(`Cannot find the servers array in ${OUT}; regenerate it in full.`);
  return new Map(JSON.parse(match[1]).map((s) => [s.slug, s]));
}

const only = parseOnly(process.argv.slice(2));
const fresh = readIndex()
  .map(shape)
  .filter(Boolean)
  .filter((s) => !only || only.includes(s.slug));

if (only) {
  const got = fresh.map((s) => s.slug);
  const failed = only.filter((s) => !got.includes(s) || !fresh.find((f) => f.slug === s).commandCount);
  if (failed.length) {
    throw new Error(
      `Could not describe: ${failed.join(", ")}. Put the CLI on PATH or set ARSENAL_WORKSPACE.`,
    );
  }
}

const merged = only ? readCommitted() : new Map();
for (const s of fresh) merged.set(s.slug, s);

const servers = [...merged.values()]
  .filter((s) => ORDER.includes(s.slug))
  .sort((a, b) => ORDER.indexOf(a.slug) - ORDER.indexOf(b.slug));

// An entry with no commands is a tool that failed to describe itself (shape()
// still returns its editorial copy), so it must not count as described.
if (servers.filter((s) => s.commandCount > 0).length !== ORDER.length) {
  const found = servers.filter((s) => s.commandCount > 0).map((s) => s.slug);
  const missing = ORDER.filter((s) => !found.includes(s));
  throw new Error(
    `Only ${found.length}/${ORDER.length} servers described. Missing: ${missing.join(", ")}. ` +
      "Run `arsenal doctor --prefer source` to see which one failed to describe itself.",
  );
}

const banner = `// GENERATED by scripts/generate-content.mjs — do not edit by hand.
// Source: \`arsenal index --refresh\`, i.e. each CLI's own \`describe --json\`.
// Regenerate with: npm run content
`;

const body = `${banner}
export type Accent = "blue" | "red" | "green" | "yellow";

export interface Command {
  name: string;
  summary: string;
  rowFields: string[];
  example: string | null;
  network: boolean;
}

export interface Server {
  slug: string;
  name: string;
  pkg: string;
  ecosystem: "pypi" | "npm" | "nuget";
  install: string;
  tagline: string;
  blurb: string;
  accent: Accent;
  asks: string[];
  version: string;
  auth: "none" | "optional" | "required";
  tags: string[];
  formats: string[];
  api: string | null;
  baseUrl: string | null;
  exitCodes: Record<string, string>;
  commandCount: number;
  commands: Command[];
}

export const servers: Server[] = ${JSON.stringify(servers, null, 2)};

export const totalCommands = servers.reduce((n, s) => n + s.commandCount, 0);

export function serverBySlug(slug: string): Server | undefined {
  return servers.find((s) => s.slug === slug);
}
`;

mkdirSync(dirname(OUT), { recursive: true });
writeFileSync(OUT, body, "utf8");

const total = servers.reduce((n, s) => n + s.commandCount, 0);
console.log(`wrote ${OUT}`);
console.log(`${servers.length} servers, ${total} commands`);
