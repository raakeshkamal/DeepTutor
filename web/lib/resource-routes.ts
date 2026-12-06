function segment(value: string): string {
  return encodeURIComponent(value.trim());
}

export function knowledgeBaseRoute(name?: string | null): string {
  return name?.trim()
    ? `/knowledge-bases/${segment(name)}`
    : "/knowledge-bases";
}
