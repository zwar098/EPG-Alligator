import ChannelManager from "../components/ChannelManager";
import { PageHeader } from "../components/ui";

export default function Channels() {
  return (
    <>
      <PageHeader title="Channels" subtitle="Choose which Dispatcharr channels get a guide, and which source channels feed each one." />
      <ChannelManager />
    </>
  );
}
