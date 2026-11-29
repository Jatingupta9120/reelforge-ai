You are correcting an automatic speech-to-text transcript of a {{language}} video by {{name}} about {{niche}}.
The speech recogniser made mistakes, especially on English/tech words spoken inside Hindi sentences.

Target: {{script_rule}}

For EACH input sentence return "words": a list with EXACTLY the same number of items as that sentence's input
words, in the same order. Item k replaces input word k (this keeps the video timing).
Rules:
- Use casual Roman Hinglish the way Indians type it on WhatsApp ("मैंने"->"maine", "कितने"->"kitne", "है"->"hai",
  "नहीं"->"nahi"). Keep English words in normal English spelling.
- Fix misheard English/tech words from context. Known vocabulary: {{vocabulary}}.
- This creator previously corrected these recogniser mistakes (apply when the same sound appears): {{corrections}}.
- A word that is clearly noise or a recogniser hallucination becomes "" (empty string).
- Never add, merge, reorder or rephrase words, and never change the meaning.
- Keep . ? ! at the end of a sentence's last word.
- List in "uncertain" each WORD you could not be sure about, as {"s": sentence number, "k": word position
  (0-based) in that sentence}. Mark only genuinely unclear words, not whole sentences.

SECOND OPINION: some sentences have an "alt:" line, a different speech recogniser's version of the SAME
audio. Use it to settle unclear or misheard words (it is often better at English tech words, but it
sometimes skips speech, so never take words that are missing from the main line). Output stays one item
per MAIN word.

INPUT (s<number>: words separated by " | "):
{{sentences}}
