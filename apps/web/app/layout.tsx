import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Group Friends · Voice room",
  description: "A vibrant private voice room for you and four friends.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
