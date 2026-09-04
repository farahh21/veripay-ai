import axios, { type AxiosError } from "axios";
import { API_BASE_URL } from "../utils/constants";
import type {
  CaseListItem,
  DashboardMetrics,
  PaymentCase,
} from "../types/case";
import type { AuthResponse, User } from "../types/auth";
import type { VendorAlias } from "../types/settings";

const AUTH_TOKEN_KEY = "financeAiAuthToken";

const client = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
});

client.interceptors.request.use((config) => {
  const token = localStorage.getItem(AUTH_TOKEN_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

client.interceptors.response.use(
  (res) => res,
  (error) => {
    // An expired/invalid session on any call (not just /auth/me) - clear it
    // so the next navigation/refresh sends the user back to /login instead
    // of leaving a dead token around causing confusing 401s everywhere.
    if (axios.isAxiosError(error) && error.response?.status === 401 && error.config?.url !== "/auth/login") {
      localStorage.removeItem(AUTH_TOKEN_KEY);
    }
    return Promise.reject(error);
  }
);

export function getStoredToken(): string | null {
  return localStorage.getItem(AUTH_TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(AUTH_TOKEN_KEY, token);
  } else {
    localStorage.removeItem(AUTH_TOKEN_KEY);
  }
}

export class ApiError extends Error {}

function friendlyMessage(error: unknown): string {
  const axiosErr = error as AxiosError<{ detail?: string }>;
  if (axiosErr?.response?.data?.detail) {
    return axiosErr.response.data.detail;
  }
  if (axiosErr?.code === "ECONNABORTED") {
    return "The request took too long to respond. Please try again.";
  }
  if (axiosErr?.message === "Network Error" || !axiosErr?.response) {
    return "Could not reach the VeriPay AI backend. Make sure it is running, then try again.";
  }
  return "Something went wrong. Please try again.";
}

async function call<T>(promise: Promise<{ data: T }>): Promise<T> {
  try {
    const res = await promise;
    return res.data;
  } catch (error) {
    throw new ApiError(friendlyMessage(error));
  }
}

export function createCase(notes?: string): Promise<PaymentCase> {
  return call(client.post("/cases", notes ? { notes } : {}));
}

export function createCaseFromEmail(file: File): Promise<PaymentCase> {
  const form = new FormData();
  form.append("file", file);
  return call(client.post("/cases/from-email", form));
}

export function getCases(): Promise<CaseListItem[]> {
  return call(client.get("/cases"));
}

export function getCase(caseId: string): Promise<PaymentCase> {
  return call(client.get(`/cases/${caseId}`));
}

export function getMetrics(): Promise<DashboardMetrics> {
  return call(client.get("/cases/metrics"));
}

export function deleteCase(caseId: string): Promise<{ detail: string }> {
  return call(client.delete(`/cases/${caseId}`));
}

export function uploadOracleDocument(caseId: string, file: File): Promise<PaymentCase> {
  const form = new FormData();
  form.append("file", file);
  return call(client.post(`/cases/${caseId}/oracle-document`, form));
}

export function submitOracleText(caseId: string, text: string): Promise<PaymentCase> {
  return call(client.post(`/cases/${caseId}/oracle-text`, { text }));
}

export function uploadOracleImage(caseId: string, file: File): Promise<PaymentCase> {
  const form = new FormData();
  form.append("file", file);
  return call(client.post(`/cases/${caseId}/oracle-image`, form));
}

export function uploadSupportingDocuments(caseId: string, files: File[]): Promise<PaymentCase> {
  const form = new FormData();
  files.forEach((file) => form.append("files", file));
  return call(client.post(`/cases/${caseId}/supporting-documents`, form));
}

export function runVerification(caseId: string): Promise<PaymentCase> {
  return call(client.post(`/cases/${caseId}/verify`));
}

export function approveFinance(caseId: string, remarks: string): Promise<PaymentCase> {
  return call(client.post(`/cases/${caseId}/finance/approve`, { remarks }));
}

export function rejectFinance(caseId: string, remarks: string): Promise<PaymentCase> {
  return call(client.post(`/cases/${caseId}/finance/reject`, { remarks }));
}

export function approveAudit(caseId: string, remarks: string): Promise<PaymentCase> {
  return call(client.post(`/cases/${caseId}/audit/approve`, { remarks }));
}

export function rejectAudit(caseId: string, remarks: string): Promise<PaymentCase> {
  return call(client.post(`/cases/${caseId}/audit/reject`, { remarks }));
}

export function documentDownloadUrl(caseId: string, docId: string): string {
  return `${API_BASE_URL}/cases/${caseId}/documents/${docId}/download`;
}

export function signup(name: string, email: string, password: string): Promise<AuthResponse> {
  return call(client.post("/auth/signup", { name, email, password }));
}

export function login(email: string, password: string): Promise<AuthResponse> {
  return call(client.post("/auth/login", { email, password }));
}

export function logoutRequest(): Promise<{ detail: string }> {
  return call(client.post("/auth/logout"));
}

export function getMe(): Promise<User> {
  return call(client.get("/auth/me"));
}

export function getVendorAliases(): Promise<VendorAlias[]> {
  return call(client.get("/settings/vendor-aliases"));
}

export function createVendorAlias(aliasName: string, canonicalName: string): Promise<VendorAlias> {
  return call(client.post("/settings/vendor-aliases", { alias_name: aliasName, canonical_name: canonicalName }));
}

export function deleteVendorAlias(id: number): Promise<{ detail: string }> {
  return call(client.delete(`/settings/vendor-aliases/${id}`));
}
