// Same rule as app/speech.py: characters as they are spoken (digits and symbols expanded).
// tests/test_speech.py runs this file with Node and compares it with the Python version.
(function (root) {
  const DENSE = new Set(["ja", "zh", "ko", "th"]);
  const SYMBOLS = { "%": 7, "&": 3, "+": 4, "=": 5, "@": 2, "$": 6, "€": 4, "£": 5, "#": 6, "/": 3 };
  function spokenLength(text, lang) {
    text = String(text || "").trim();
    if (!text) return 0;
    const dense = DENSE.has(lang), perDigit = dense ? 1.5 : 4;
    let n = 0;
    text = text.replace(/[0-9]+(?:[.,][0-9]+)*/g, (m) => { n += m.replace(/[^0-9]/g, "").length * perDigit; return " "; });
    for (const [sym, cost] of Object.entries(SYMBOLS)) {
      const k = text.split(sym).length - 1;
      if (k) { n += k * (dense ? 2 : cost); text = text.split(sym).join(" "); }
    }
    text = text.replace(/[\s"'“”‘’«»()\[\]{}*_~…]+/g, " ").trim();
    return Math.round(n + [...text].length);
  }
  root.spokenLength = spokenLength;
  if (typeof module !== "undefined") module.exports = { spokenLength };
})(typeof window !== "undefined" ? window : globalThis);
