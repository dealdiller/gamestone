import "@fontsource-variable/inter";
import "./globals.css";

export const metadata = {
  title: "Задачи · Gamestone",
  description: "Учебная панель задач Gamestone",
  icons: { icon: "data:," },
};

export default function Layout({ children }) {
  return <html lang="ru"><body>{children}</body></html>;
}
