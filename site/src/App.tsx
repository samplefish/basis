import { Component, useEffect, type ReactNode } from "react";
import { Link, NavLink, Route, Routes, useLocation } from "react-router";
import { useData, type Meta } from "./lib/data";
import { date } from "./lib/format";
import Home from "./pages/Home";
import Explorer from "./pages/Explorer";
import Ticker from "./pages/Ticker";
import Signals from "./pages/Signals";
import Macro from "./pages/Macro";
import About from "./pages/About";

function ScrollToTop() {
  const { pathname } = useLocation();
  // Braces matter: an effect's return value is its cleanup, and in current browsers
  // window.scrollTo returns a Promise. Returning it crashed the app on the next navigation.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}

/** If a page throws, show a message (and recover on the next navigation) instead of a blank screen. */
class PageErrorBoundary extends Component<{ children: ReactNode; resetKey: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidUpdate(prev: { resetKey: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }
  render() {
    return this.state.error
      ? <p className="error">Something went wrong on this page ({this.state.error.message}). <Link to="/">Back to findings</Link></p>
      : this.props.children;
  }
}

export default function App() {
  const meta = useData<Meta>("meta.json");
  const { pathname } = useLocation();
  return (
    <>
      <ScrollToTop />
      <header className="site">
        <div className="shell">
          <Link to="/" className="brand" aria-label="basis home">
            <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden>
              <rect width="32" height="32" rx="7" fill="var(--series-1)" />
              <path d="M7 21l6-6 4 4 8-9" stroke="white" strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            basis
          </Link>
          <nav className="main">
            <NavLink to="/" end>Findings</NavLink>
            <NavLink to="/tickers">Explorer</NavLink>
            <NavLink to="/signals">Signals</NavLink>
            <NavLink to="/macro">Macro</NavLink>
            <NavLink to="/about">How it's built</NavLink>
          </nav>
        </div>
      </header>
      <main className="shell">
        <PageErrorBoundary resetKey={pathname}>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/tickers" element={<Explorer />} />
          <Route path="/ticker/:symbol" element={<Ticker />} />
          <Route path="/signals" element={<Signals />} />
          <Route path="/macro" element={<Macro />} />
          <Route path="/about" element={<About />} />
          <Route path="*" element={<p className="loading">Page not found. <Link to="/">Back to findings</Link></p>} />
        </Routes>
        </PageErrorBoundary>
      </main>
      <footer className="site">
        <div className="shell">
          <span>
            Prices: Tiingo · Fundamentals: SEC EDGAR · News: Finnhub · Macro: FRED, Federal Reserve Bank of St. Louis.
            Not investment advice.
          </span>
          <span>{meta.data ? `Data as of ${date(meta.data.as_of)}` : ""}</span>
        </div>
      </footer>
    </>
  );
}
