"use client";

import { useState } from "react";

export default function UrlForm({
  disabled,
  onSubmit,
}: {
  disabled: boolean;
  onSubmit: (url: string) => void;
}) {
  const [value, setValue] = useState("");

  return (
    <form
      className="flex gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (value.trim()) onSubmit(value.trim());
      }}
    >
      <input
        type="url"
        required
        value={value}
        onChange={(event) => setValue(event.target.value)}
        placeholder="https://www.youtube.com/watch?v=…"
        disabled={disabled}
        className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-4 py-3 text-sm outline-none focus:border-sky-500 disabled:opacity-50"
      />
      <button
        type="submit"
        disabled={disabled}
        className="rounded-lg bg-sky-600 px-5 py-3 text-sm font-semibold hover:bg-sky-500 disabled:opacity-50"
      >
        Fetch
      </button>
    </form>
  );
}