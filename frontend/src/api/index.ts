import { config } from "../config";
import { createHttpApi } from "./http/adapter";
import { createMockApi } from "./mock/adapter";
export const api =
  config.mode === "mock" ? createMockApi() : createHttpApi(config.apiBase);
