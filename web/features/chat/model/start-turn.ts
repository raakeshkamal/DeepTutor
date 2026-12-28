import type {
  BookReference,
  LLMSelection,
  MasteryCardAnswer,
  MasteryCardSkip,
  MemoryReferences,
  OutgoingAttachment,
  ReadingReference,
  ReadingViewport,
  TimedMediaViewport,
} from "@/contracts/generated/turn-protocol";

export interface StartTurnInput {
  workspaceId?: string | null;
  content: string;
  clientSubmissionId?: string | null;
  capability?: string | null;
  sessionId?: string | null;
  tools?: string[] | null;
  knowledgeBases?: string[];
  language?: string | null;
  /** Omit to preserve the session's selector; null explicitly clears it. */
  replyLanguageOverride?: string | null;
  capabilityConfig?: Record<string, unknown>;
  allowedCapabilityConfigKeys?: readonly string[];
  attachments?: OutgoingAttachment[];
  historyReferences?: string[];
  questionNotebookReferences?: number[];
  bookReferences?: BookReference[];
  readingReferences?: ReadingReference[];
  memoryReferences?: MemoryReferences;
  llmSelection?: LLMSelection | null;
  workspaceMode?: string | null;
  masteryPathId?: string | null;
  masterySessionMode?: string | null;
  noteDocumentId?: string | null;
  noteGeneration?: { block_id: string; kind?: string } | null;
  masteryPathLeaseManaged?: boolean;
  masteryAnswer?: MasteryCardAnswer | null;
  masterySkip?: MasteryCardSkip | null;
  readingMaterialId?: string | null;
  readingMaterialRevision?: number | null;
  readingWorkspaceId?: string | null;
  readingViewport?: ReadingViewport | null;
  timedMediaId?: string | null;
  timedMediaViewport?: TimedMediaViewport | null;
  parentMessageId?: number | null;
  persistUserMessage?: boolean;
  supersededTurnId?: string | null;
  followupQuestionContext?: Record<string, unknown> | null;
  selectionTutorContext?: Record<string, unknown> | null;
  subagentConsultBudget?: number | null;
  autoRoute?: boolean | null;
  /** Run `capability` for this turn only; the session keeps its own mode. */
  capabilityOnce?: boolean;
}

export interface LegacySendMessageArguments {
  content: string;
  attachments?: OutgoingAttachment[];
  config?: Record<string, unknown>;
  historyReferences?: string[];
  questionNotebookReferences?: number[];
  memoryReferences?: MemoryReferences;
}
