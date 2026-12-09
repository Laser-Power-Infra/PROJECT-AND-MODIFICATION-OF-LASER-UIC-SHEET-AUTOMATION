import { redirect } from "next/navigation";

// Start page = LASER jobs (UIC is one click away on the same page)
export default function Home() {
  redirect("/jobs/laser");
}
