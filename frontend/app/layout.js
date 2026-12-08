import "./style.css";

export const metadata = {
  title: "Atlas — ask the Azure SDK and the docs",
  description: "Routes a question to expert agents over the installed Azure SDK and live Microsoft Learn, and shows its work.",
};
export const viewport = {width: "device-width", initialScale: 1, colorScheme: "light dark"};

export default function Layout({children}) {
  return (
    <html lang="en">
      <body>
        <a className="skip" href="#main">Skip to content</a>
        {children}
      </body>
    </html>
  );
}
