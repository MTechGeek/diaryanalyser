import { getStore } from "@netlify/blobs";
import { serve } from "../../door.mjs";

export default (request, context) => serve(request, getStore({ name: "diary", consistency: "strong" }), context.ip);
export const config = { path: "/store/*" };
