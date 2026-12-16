// Nhà cung cấp mà backend nhận key (official_connections trong src/gateway/adapters/litellm_provider.py).
// Thiếu hãng ở đây thì form provider không có ô nhập key cho hãng đó; test so với backend.
export const PROVIDER_VENDORS = {
  openai: { label: "OpenAI", base_url: "https://api.openai.com/v1", secret_ref: "OPENAI_API_KEY" },
  gemini: { label: "Google Gemini", base_url: "https://generativelanguage.googleapis.com/v1beta", secret_ref: "GEMINI_API_KEY" },
  anthropic: { label: "Anthropic (Claude)", base_url: "https://api.anthropic.com/v1", secret_ref: "ANTHROPIC_API_KEY" },
  deepseek: { label: "DeepSeek", base_url: "https://api.deepseek.com/v1", secret_ref: "DEEPSEEK_API_KEY" },
  alibaba: { label: "Alibaba (Qwen)", base_url: "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", secret_ref: "DASHSCOPE_API_KEY" },
  groq: { label: "Groq", base_url: "https://api.groq.com/openai/v1", secret_ref: "GROQ_API_KEY" },
} as const;

export type ProviderVendor = keyof typeof PROVIDER_VENDORS;

/** Hãng của provider đã có, nhận theo endpoint; endpoint lạ thì không có. */
export function vendorOfEndpoint(baseUrl: string | undefined): ProviderVendor | undefined {
  return (Object.keys(PROVIDER_VENDORS) as ProviderVendor[]).find((key) => PROVIDER_VENDORS[key].base_url === baseUrl);
}
