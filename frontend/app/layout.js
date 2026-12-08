import Providers from "./providers";

export const metadata = {
  title: "Atlas — adaptive retrieval router",
  description: "Ask about Azure. Watch expert agents route, retrieve, verify and cite — with every step inspectable.",
};
export const viewport = {width: "device-width", initialScale: 1};

export default function Layout({children}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body><Providers>{children}</Providers></body>
    </html>
  );
}
