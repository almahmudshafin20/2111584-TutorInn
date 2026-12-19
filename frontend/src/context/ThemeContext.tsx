import { createContext, useContext, useEffect, useState, type ReactNode } from "react"

export type Theme = "light" | "dark"
export type PaletteId = "royal-blue" | "charcoal-red" | "nude-mocha" | "teal-peach" | "strawberry-scarlet" | "grape-orchid" | "lemon-olive" | "passion-aubergine" | "peach-vermilion" | "orange-cream" | "deep-teal-fuchsia" | "warm-umber-cyan" | "sky-blue-cloudy" | "sapphire-neon" | "red-orange-punk" | "brown-cream-baby-blue" | "sage-tomato" | "gray-silver-yellow"

// Each palette's swatches are shown in the picker. themeColor sets the browser toolbar colour for Day and Night.
export const THEME_PALETTES: { id: PaletteId; name: string; colors: [string, string, string]; themeColor: { light: string; dark: string } }[] = [
  { id: "royal-blue", name: "Royal Blue", colors: ["#F7F9FC", "#2457D6", "#17233C"], themeColor: { light: "#F7F9FC", dark: "#17191D" } },
  { id: "charcoal-red", name: "Charcoal & Red", colors: ["#1C1C1C", "#EDE6D8", "#B3261E"], themeColor: { light: "#EDE6D8", dark: "#171717" } },
  { id: "nude-mocha", name: "Nude & Mocha", colors: ["#F2E4DA", "#5E4B42", "#B87866"], themeColor: { light: "#F2E4DA", dark: "#211B19" } },
  { id: "teal-peach", name: "Teal & Peach", colors: ["#F4F8FA", "#0F3D47", "#F59E7B"], themeColor: { light: "#F4F8FA", dark: "#14272B" } },
  { id: "strawberry-scarlet", name: "Strawberry Scarlet", colors: ["#CF0023", "#F4A7B9", "#FFF8F0"], themeColor: { light: "#FFF8F0", dark: "#250F18" } },
  { id: "grape-orchid", name: "Grape Orchid", colors: ["#44095C", "#8E3483", "#EFC9FF"], themeColor: { light: "#F8F3FB", dark: "#1D1523" } },
  { id: "lemon-olive", name: "Lemon & Olive", colors: ["#FFD600", "#FCE3A7", "#3A6B35"], themeColor: { light: "#FFFBEA", dark: "#131C1A" } },
  { id: "passion-aubergine", name: "Passion Aubergine", colors: ["#480D4E", "#F5B700", "#F4EFE1"], themeColor: { light: "#FBF7EC", dark: "#15111D" } },
  { id: "peach-vermilion", name: "Peach & Vermilion", colors: ["#C93A1A", "#FFAA7E", "#FFF3EA"], themeColor: { light: "#FFF4EC", dark: "#241616" } },
  { id: "orange-cream", name: "Orange & Cream", colors: ["#E8561B", "#F5EBD5", "#C6F432"], themeColor: { light: "#F5EBD5", dark: "#281917" } },
  { id: "deep-teal-fuchsia", name: "Deep Teal & Fuchsia", colors: ["#0F4A4F", "#F4F1EA", "#E0399A"], themeColor: { light: "#F4F1EA", dark: "#0E181D" } },
  { id: "warm-umber-cyan", name: "Warm Umber & Galaxy Cyan", colors: ["#3B1F12", "#F5EBD5", "#1CC8E0"], themeColor: { light: "#F5EBD5", dark: "#131316" } },
  { id: "sky-blue-cloudy", name: "Sky Blue & Cloudy White", colors: ["#1E88E5", "#F5F9FD", "#E8462B"], themeColor: { light: "#F5F9FD", dark: "#101F2F" } },
  { id: "sapphire-neon", name: "Sapphire & Neon Jade", colors: ["#1D3FAC", "#1BA3E6", "#8CFF9A"], themeColor: { light: "#F4F7FF", dark: "#101728" } },
  { id: "red-orange-punk", name: "Red Orange & Yellow Punk", colors: ["#E63B2E", "#FAFAFA", "#D7FF3B"], themeColor: { light: "#FAFAFA", dark: "#281619" } },
  { id: "brown-cream-baby-blue", name: "Brown, Cream & Baby Blue", colors: ["#3D2418", "#F2E8D5", "#8FC6F5"], themeColor: { light: "#F2E8D5", dark: "#141316" } },
  { id: "sage-tomato", name: "Sage & Tomato Red", colors: ["#8FAF8A", "#F7F7EF", "#E0533D"], themeColor: { light: "#F7F7EF", dark: "#27191B" } },
  { id: "gray-silver-yellow", name: "Gray, Silver & Yellow", colors: ["#2B2D31", "#DEE0E3", "#FFC83C"], themeColor: { light: "#EEF0F2", dark: "#111419" } },
]

type ThemeContextValue = {
  theme: Theme
  palette: PaletteId
  setTheme: (theme: Theme) => void
  setPalette: (palette: PaletteId) => void
  toggleTheme: () => void
}
const ThemeContext = createContext<ThemeContextValue | null>(null)

function getInitialTheme(): Theme {
  try {
    return window.localStorage.getItem("tutorinn-theme") === "dark" ? "dark" : "light"
  } catch {
    return "light"
  }
}

function getInitialPalette(): PaletteId {
  try {
    const saved = window.localStorage.getItem("tutorinn-palette")
    return THEME_PALETTES.some(palette => palette.id === saved) ? saved as PaletteId : "royal-blue"
  } catch {
    return "royal-blue"
  }
}

function applyTheme(theme: Theme, palette: PaletteId) {
  const root = document.documentElement
  root.dataset.theme = theme
  root.dataset.palette = palette
  root.style.colorScheme = theme

  // Keep the browser toolbar/status area aligned with the active TutorInn theme.
  const selected = THEME_PALETTES.find(option => option.id === palette) ?? THEME_PALETTES[0]
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? selected.themeColor.dark : selected.themeColor.light)

  try {
    window.localStorage.setItem("tutorinn-theme", theme)
    window.localStorage.setItem("tutorinn-palette", palette)
  } catch {
    // Theme switching remains available for this session when storage is unavailable.
  }
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(getInitialTheme)
  const [palette, setPaletteState] = useState<PaletteId>(getInitialPalette)

  useEffect(() => {
    applyTheme(theme, palette)
  }, [theme, palette])

  function setTheme(nextTheme: Theme) {
    // Apply the visual theme synchronously so there is no frame of stale styling.
    applyTheme(nextTheme, palette)
    setThemeState(nextTheme)
  }

  function setPalette(nextPalette: PaletteId) {
    applyTheme(theme, nextPalette)
    setPaletteState(nextPalette)
  }

  function toggleTheme() {
    setTheme(theme === "dark" ? "light" : "dark")
  }

  return <ThemeContext.Provider value={{ theme, palette, setTheme, setPalette, toggleTheme }}>{children}</ThemeContext.Provider>
}

export function useTheme() {
  const context = useContext(ThemeContext)
  if (!context) throw new Error("useTheme must be used inside ThemeProvider")
  return context
}
