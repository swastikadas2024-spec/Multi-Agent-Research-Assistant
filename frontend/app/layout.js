import "./globals.css";
import { AuthProvider } from "./context/AuthContext";

export const metadata = {
  title: "Research Agent Control Room",
  description: "Live multi-agent research with streaming progress"
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>
        <AuthProvider>
          {children}
        </AuthProvider>
      </body>
    </html>
  );
}
