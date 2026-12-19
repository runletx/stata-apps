import { App } from "@modelcontextprotocol/ext-apps";
import "../design";
import { createRoot } from "react-dom/client";
import "../style.css";
import "./kit.css";
import { KitApp } from "./KitApp";
import { HttpKitTransport, McpKitTransport, type KitTransport } from "./transport";

// Kit panel entry (ui://stata-apps/chart.html). Same page in an MCP Apps iframe and in the companion browser
// (the server injects <meta name="stata-apps-transport" content="http"> + the CSRF token there).
const meta = (name: string) => document.querySelector(`meta[name="${name}"]`)?.getAttribute("content") ?? null;
const transport: KitTransport = meta("stata-apps-transport") === "http"
  ? new HttpKitTransport(meta("stata-apps-csrf") ?? "")
  : new McpKitTransport(new App({ name: "stata-apps-kit", version: "0.0.1" }, {}));
createRoot(document.getElementById("root")!).render(<KitApp transport={transport} engineHint={meta("stata-apps-engine")} />);
