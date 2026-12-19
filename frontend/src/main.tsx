import { App } from "@modelcontextprotocol/ext-apps";
import "./design";
import { createRoot } from "react-dom/client";
import { Lab } from "./Lab";
import { HttpTransport, McpAppsTransport, type EngineTransport } from "./transport";
import "./style.css";

// One build, two modes. The companion browser server injects
//   <meta name="stata-apps-transport" content="http"> + <meta name="stata-apps-csrf" ...>
// into the page it serves; inside an MCP Apps host iframe there is no such tag.
const meta = (name: string) => document.querySelector(`meta[name="${name}"]`)?.getAttribute("content") ?? null;

let transport: EngineTransport;
if (meta("stata-apps-transport") === "http") {
  transport = new HttpTransport("", meta("stata-apps-csrf") ?? "");
} else {
  transport = new McpAppsTransport(new App({ name: "stata-apps-event-study-lab", version: "0.0.1" }, {}));
}
createRoot(document.getElementById("root")!).render(<Lab transport={transport} engineHint={meta("stata-apps-engine")} />);
