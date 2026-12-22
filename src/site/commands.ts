/** The commands a visitor runs on his own machine; foss_audit/web.py parses their output. */
export const COMMANDS = [
  { icon: "pacman", command: "LC_ALL=C pacman -Qi" },
  { icon: "rpm", command: String.raw`rpm -qa --qf '%{NAME}\t%{VERSION}-%{RELEASE}\t%{LICENSE}\t%{URL}\n'` },
  {
    icon: "pip",
    command: `python3 -c 'import json,importlib.metadata as m;print(json.dumps([{"name":d.metadata["Name"],"version":d.version,"license":d.metadata.get("License-Expression") or d.metadata.get("License") or ", ".join(c.split(" :: ")[-1] for c in d.metadata.get_all("Classifier",[]) if c.startswith("License ::")),"url":d.metadata.get("Home-page") or ""} for d in m.distributions()]))'`,
  },
  { icon: "npm", command: "npm ls -g --long --json" },
] as const;
