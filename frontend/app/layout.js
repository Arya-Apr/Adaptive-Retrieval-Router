import Providers from "./providers";

export const metadata = {
  title: "Atlas — adaptive retrieval router",
  description: "Ask about Azure, AWS or Google Cloud. Watch expert agents route, retrieve, verify and cite from each cloud's official documentation, with every step inspectable.",
};
export const viewport = {width: "device-width", initialScale: 1};

export default function Layout({children}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body><Providers>{children}</Providers></body>
    </html>
  );
}
