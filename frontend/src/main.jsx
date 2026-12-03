import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./auth";
import Layout from "./components/Layout";
import Plans from "./pages/Plans";
import Countries from "./pages/Countries";
import CountryDetail from "./pages/CountryDetail";
import GrantDetail from "./pages/GrantDetail";
import Grants from "./pages/Grants";
import Home from "./pages/Home";
import Universities from "./pages/Universities";
import UniversityDetail from "./pages/UniversityDetail";
import "./styles.css";

function NotFound() {
  return (
    <div className="page container">
      <div className="card empty">
        <h2 className="sec">Sahifa topilmadi</h2>
        <Link className="btn btn-primary" to="/">Bosh sahifaga</Link>
      </div>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <AuthProvider>
    <BrowserRouter basename="/app">
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Home />} />
          <Route path="grants" element={<Grants />} />
          <Route path="grants/:id" element={<GrantDetail />} />
          <Route path="countries" element={<Countries />} />
          <Route path="countries/:id" element={<CountryDetail />} />
          <Route path="universities" element={<Universities />} />
          <Route path="universities/:id" element={<UniversityDetail />} />
          <Route path="plans" element={<Plans />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </BrowserRouter>
    </AuthProvider>
  </React.StrictMode>,
);
