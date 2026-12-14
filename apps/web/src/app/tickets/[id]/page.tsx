import { TicketReview } from "@/components/TicketReview";

export default async function TicketDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <TicketReview ticketId={id} />;
}
