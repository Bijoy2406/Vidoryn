"use client";
import { ArrowRight, Clipboard, Link2, LoaderCircle, X } from "lucide-react";
import { useRef, useState } from "react";

export default function UrlForm({
  value,
  busy,
  onChange,
  onSubmit,
  cancel,
}: {
  value: string;
  busy: boolean;
  onChange: (url: string) => void;
  onSubmit: (url: string) => void;
  cancel: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState("");
  function change(next: string) {
    setNotice("");
    onChange(next);
  }
  async function paste() {
    try {
      const text = await navigator.clipboard.readText();
      if (!text.trim()) throw new Error();
      change(text.trim());
    } catch {
      setNotice("Paste your link directly into the field.");
    }
    input.current?.focus();
  }
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (busy) return;
          if (!value.trim()) {
            input.current?.focus();
            setNotice("Enter a YouTube link to continue.");
            return;
          }
          onSubmit(value.trim());
        }}
      >
        <div className="entry">
          <Link2 size={23} />
          <input
            ref={input}
            aria-label="YouTube URL"
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            placeholder="Paste a YouTube link here..."
            value={value}
            disabled={busy}
            onChange={(e) => change(e.target.value)}
          />
          {busy ? (
            <button type="button" onClick={cancel} aria-label="Cancel lookup">
              <X />
            </button>
          ) : value ? (
            <button
              type="button"
              onClick={() => {
                change("");
                input.current?.focus();
              }}
              aria-label="Clear link"
            >
              <X />
            </button>
          ) : (
            <button type="button" className="paste" onClick={paste}>
              <Clipboard size={16} />
              Paste
            </button>
          )}
        </div>
        <button className="primary" disabled={busy}>
          {busy ? (
            <>
              <LoaderCircle className="spin" />
              Fetching…
            </>
          ) : (
            <>
              Fetch video <ArrowRight size={20} />
            </>
          )}
        </button>
      </form>
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
    </>
  );
}
