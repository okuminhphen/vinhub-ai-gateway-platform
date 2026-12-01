import assert from "node:assert/strict";
import test from "node:test";
import { unstable_getResponseFromNextConfig } from "next/experimental/testing/server.js";
import nextConfig from "../next.config.ts";

test("the home URL redirects to sign-in", async () => {
  const response = await unstable_getResponseFromNextConfig({
    url: "https://gateway.example/",
    nextConfig,
  });

  assert.equal(response.status, 307);
  assert.equal(response.headers.get("location"), "https://gateway.example/login");
});

test("the sign-in URL is not redirected", async () => {
  const response = await unstable_getResponseFromNextConfig({
    url: "https://gateway.example/login",
    nextConfig,
  });

  assert.equal(response.headers.get("location"), null);
});
