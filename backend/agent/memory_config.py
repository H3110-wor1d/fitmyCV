# Rolling memory summarization configuration
# Current summary format version -- bump this to force regeneration
# on all existing sessions when prompt format changes
SUMMARY_VERSION = 1

# Number of most recent messages always passed verbatim to the LLM.
# Older messages are replaced by the rolling_summary SystemMessage.
RECENT_WINDOW = 12

# Fire the background summarizer when the number of messages NOT yet
# covered by the summary exceeds this threshold.
SUMMARIZATION_THRESHOLD = 12

# Below this total message count, skip summarization entirely and
# pass everything raw -- not worth the overhead on short sessions.
MIN_MESSAGES_BEFORE_SUMMARIZING = 16

# Maximum character length of the rolling summary string.
# LLM is instructed to compress harder once this is approached.
MAX_SUMMARY_CHARS = 6000  # ~1500 tokens
