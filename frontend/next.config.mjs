const dev = process.env.NODE_ENV === "development";

export default {
  ...(dev
    ? { rewrites: async () => [
        { source: "/api/:path*", destination: "http://127.0.0.1:8000/api/:path*" },
        { source: "/healthz", destination: "http://127.0.0.1:8000/healthz" },
      ] }
    : { output: "export" }),
  devIndicators: false,
  experimental: { cpus: 1 },
};
