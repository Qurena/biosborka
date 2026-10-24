import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./App";
import "./styles/reference.css";
import "./styles/app.css";
import "./styles/design.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
