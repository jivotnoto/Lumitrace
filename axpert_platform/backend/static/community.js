// No background requests. A check sends no server identity, credentials or telemetry.
window.LumitraceCommunity = (() => {
  const version = "0.1.0";
  const seen = "lumitrace.community.seen";
  const latest = "lumitrace.community.latest";
  const valid = value => /^\d{1,6}\.\d{1,6}\.\d{1,6}$/.test(value);
  function newer(value) {
    if (!valid(value)) return false;
    const parts = version.split(".").map(Number);
    const difference = value.split(".").map((n, i) => Number(n) - parts[i]).find(n => n !== 0);
    return difference > 0;
  }
  function notice() {
    try {
      const tag = localStorage.getItem(latest);
      const read = localStorage.getItem(seen);
      if (newer(tag) && read !== tag) return "Release " + tag + " available";
      if (!read) return "Community Edition: changes and compatibility";
    } catch { /* Storage is optional in private browsers. */ }
    return "";
  }
  const button = document.getElementById("release-check");
  if (button) {
    document.getElementById("community-version").textContent = version;
    const output = document.getElementById("release-result");
    try {
      const cached = localStorage.getItem(latest);
      if (newer(cached)) output.textContent = "Last check found version " + cached + ".";
      localStorage.setItem(seen, newer(cached) ? cached : version);
    } catch { /* Do not require persistent browser storage. */ }
    button.addEventListener("click", async () => {
      button.disabled = true;
      output.textContent = "Checking GitHub...";
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 8000);
      try {
        const response = await fetch("https://api.github.com/repos/jivotnoto/volmon/releases/latest", {
          credentials: "omit", referrerPolicy: "no-referrer", signal: controller.signal,
        });
        if (!response.ok) throw new Error();
        const tag = (await response.json()).tag_name.replace(/^v/, "");
        if (!valid(tag)) throw new Error();
        output.textContent = newer(tag) ? "Version " + tag + " available. Read the release notes before updating." :
          "No newer stable version found.";
        try { localStorage.setItem(latest, tag); } catch { /* Session only. */ }
      } catch {
        output.textContent = "No public release information available. Local monitoring is unaffected.";
      } finally {
        clearTimeout(timer);
        button.disabled = false;
      }
    });
  }
  return { notice };
})();
