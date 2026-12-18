declare module "katex" {
  export interface KatexOptions {
    displayMode?: boolean;
    output?: "html" | "mathml" | "htmlAndMathml";
    leqno?: boolean;
    fleqn?: boolean;
    throwOnError?: boolean;
    errorColor?: string;
    macros?: Record<string, string>;
    minRuleThickness?: number;
    colorIsTextColor?: boolean;
    maxSize?: number;
    maxExpand?: number;
    strict?: boolean | "ignore" | "warn" | "error";
    trust?: boolean | ((context: Record<string, unknown>) => boolean);
    globalGroup?: boolean;
  }

  const katex: {
    renderToString(tex: string, options?: KatexOptions): string;
  };

  export default katex;
}
