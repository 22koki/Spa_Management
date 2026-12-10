import { Navigate, useSearchParams } from "react-router-dom";
import { bookingLink } from "../departments";

export default function BookService() {
  const [params] = useSearchParams();
  return <Navigate to={bookingLink("spa", params.get("service"))} replace/>;
}
