"use client";

import dynamic from "next/dynamic";
import { repairUnbalancedCodeFences } from "@/lib/code-fences";
import { hasMarkdownMath } from "@/lib/latex";
import SimpleMarkdownRenderer from "./SimpleMarkdownRenderer";
import type { MarkdownRendererProps } from "./markdown-renderer-types";

export type { MarkdownRendererProps } from "./markdown-renderer-types";

import RichMarkdownRenderer from "./RichMarkdownRenderer";

// Mastery-only: question stems and options can contain fenced code. Loading
// the rich renderer directly removes a next/dynamic boundary that never
// resolves under the vitest harness, so those blocks render deterministically.

function detectCodeContent(content: string): boolean {
  // Match any opening triple-backtick, even before the language identifier
  // arrives. Otherwise streaming flips Simple→Rich the moment the language
  // tag lands a few tokens after the fence.
  return /```/.test(content);
}

function detectMermaidContent(content: string): boolean {
  // editor.md style ```flow / ```seq / ```sequence fences are converted to
  // mermaid by processMarkdownContent, so they need to enable the mermaid path
  // as well. Otherwise the converted blocks fall through to the code renderer.
  return /```(?:mermaid|flow|seq|sequence)\b/i.test(content);
}

function detectHtmlContent(content: string): boolean {
  return /<\/?[A-Za-z][\w:-]*(\s|>)/.test(content);
}

export default function MarkdownRenderer({
  content,
  learningTextSize,
  className = "",
  variant = "default",
  enableMath,
  enableCode,
  enableMermaid,
  enableImages,
  allowHtml,
  trackSourceLines,
  breaks,
}: MarkdownRendererProps) {
  // A model that forgets a closing fence would otherwise turn the rest of the
  // answer into one code block. Repair before detection, so the repaired text
  // also decides which renderer mounts.
  const text = repairUnbalancedCodeFences(content);
  const resolvedEnableMath = enableMath ?? hasMarkdownMath(text);
  const resolvedEnableCode = enableCode ?? detectCodeContent(text);
  const resolvedEnableMermaid = enableMermaid ?? detectMermaidContent(text);
  const resolvedAllowHtml = allowHtml ?? detectHtmlContent(text);
  // Detection above is intentionally monotonic — once any of the rich
  // triggers fire, more tokens never un-fire them. Combined with the
  // append-only nature of streaming content this gives us a stable
  // Simple→Rich one-way transition (the Rich subtree mounts once and
  // stays). No additional lock state is needed.
  //
  // `trace` is not excluded. It used to be, which pinned every trace bubble to
  // the Simple renderer and left `RichMarkdownRenderer`'s whole `trace` branch
  // unreachable — so a tutoring round that reasoned in formulas printed raw
  // `$y'' + 2y' + 5y = 0$` at the reader. The trigger is the content, not the
  // surface: a trace bubble with no math still takes the cheap path.
  const shouldUseRich =
    trackSourceLines ||
    resolvedEnableMath ||
    resolvedEnableCode ||
    resolvedEnableMermaid ||
    resolvedAllowHtml;

  if (!shouldUseRich) {
    return (
      <SimpleMarkdownRenderer
        content={text}
        learningTextSize={learningTextSize}
        className={className}
        variant={variant}
        breaks={breaks}
      />
    );
  }

  return (
    <RichMarkdownRenderer
      content={text}
      learningTextSize={learningTextSize}
      className={className}
      variant={variant}
      enableMath={resolvedEnableMath}
      enableCode={resolvedEnableCode}
      enableMermaid={resolvedEnableMermaid}
      enableImages={enableImages}
      allowHtml={resolvedAllowHtml}
      trackSourceLines={trackSourceLines}
      breaks={breaks}
    />
  );
}
