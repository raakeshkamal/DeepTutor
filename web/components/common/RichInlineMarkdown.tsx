"use client";

import React, { useEffect, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { processLatexContent } from "@/lib/latex";

type Plugins = {
  remarkMath?: unknown;
  rehypeKatex?: unknown;
};

let pluginsPromise: Promise<Plugins> | null = null;
let cachedPlugins: Plugins | null = null;

/** Load the math plugins once per page. Re-importing them for every newly
 *  mounted message left `$…$` visible as raw text for a frame. */
function loadPlugins(): Promise<Plugins> {
  if (!pluginsPromise) {
    pluginsPromise = Promise.all([
      import("remark-math"),
      import("rehype-katex"),
      import("katex/dist/katex.min.css"),
    ]).then(([remarkMath, rehypeKatex]) => {
      const loaded: Plugins = {
        remarkMath: remarkMath.default,
        rehypeKatex: rehypeKatex.default,
      };
      cachedPlugins = loaded;
      return loaded;
    });
  }
  return pluginsPromise;
}

/**
 * Phrasing-only components.
 *
 * The host is frequently a `<button>` or a `<span>`, whose content model is
 * phrasing content — a `<p>` there is invalid markup and drags the block
 * spacing of the surrounding renderer in with it. Paragraphs and headings
 * collapse to their children. Fenced code uses a span styled as a block so
 * multiline answer choices can stay inside their native buttons.
 */
const COMPONENTS = {
  p: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  h1: ({ children }: { children?: React.ReactNode }) => (
    <strong>{children}</strong>
  ),
  h2: ({ children }: { children?: React.ReactNode }) => (
    <strong>{children}</strong>
  ),
  h3: ({ children }: { children?: React.ReactNode }) => (
    <strong>{children}</strong>
  ),
  pre: ({ children }: { children?: React.ReactNode }) => (
    <span className="my-1 block max-w-full overflow-x-auto whitespace-pre rounded-md bg-[var(--muted)] px-3 py-2 [&>code]:bg-transparent [&>code]:p-0">
      {children}
    </span>
  ),
  code: ({ children }: { children?: React.ReactNode }) => (
    <code className="rounded bg-[color-mix(in_srgb,var(--foreground)_8%,transparent)] px-1 py-px font-mono text-[0.92em]">
      {children}
    </code>
  ),
  a: ({ children }: { children?: React.ReactNode }) => (
    <span className="underline underline-offset-2">{children}</span>
  ),
  // A question stem is one line; a hard break inside it should not open a
  // block box the card then has to lay out around.
  br: () => <span> </span>,
} as const;

export default function RichInlineMarkdown({ content }: { content: string }) {
  const [plugins, setPlugins] = useState<Plugins>(() => cachedPlugins ?? {});

  useEffect(() => {
    let cancelled = false;
    void loadPlugins().then((loaded) => {
      if (!cancelled) setPlugins(loaded);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const remarkPlugins: any[] = [remarkGfm];
  if (plugins.remarkMath) remarkPlugins.push(plugins.remarkMath);
  const rehypePlugins: any[] = plugins.rehypeKatex ? [plugins.rehypeKatex] : [];

  return (
    <ReactMarkdown
      remarkPlugins={remarkPlugins}
      rehypePlugins={rehypePlugins}
      components={COMPONENTS as any}
    >
      {processLatexContent(content)}
    </ReactMarkdown>
  );
}
