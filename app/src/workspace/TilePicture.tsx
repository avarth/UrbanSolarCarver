// The picture of a tile on the start screen. The service wants the token in a header, which an <img> cannot send, so the file is fetched
// and shown from memory; it is kept there while the page is open, so coming back to the start screen shows it at once. A tile without a
// picture, or with one that cannot be read, shows a drawing of volumes.
import { useEffect, useState } from "react";
import { getPicture } from "../api_client/client";

/** The pictures read so far, by address: the address changes with the picture. */
const picturesRead = new Map<string, string>();

interface TilePictureProps {
  token: string;
  /** The address of the picture; null for a tile that has none. */
  address: string | null;
}

/** Give it the address as its key, so another picture starts afresh. */
export function TilePicture({ token, address }: TilePictureProps) {
  const [source, setSource] = useState<string | null>(address === null ? null : picturesRead.get(address) ?? null);
  useEffect(() => {
    if (address === null || picturesRead.has(address)) return;
    let shown = true;
    getPicture(token, address).then((picture) => {
      const read = picturesRead.get(address) ?? URL.createObjectURL(picture);
      picturesRead.set(address, read);
      if (shown) setSource(read);
    }).catch(() => {});       // the drawing stays; a service that is gone is said by the requests of the page itself
    return () => { shown = false; };
  }, [token, address]);
  return (
    <span className="start-tile-picture">
      {source !== null ? <img src={source} alt="" /> : (
        <svg viewBox="0 0 160 96" aria-hidden="true">
          <path className="start-tile-side" d="M52 50 68 58 68 76 52 68zM80 30 98 39 98 76 80 67z" />
          <path className="start-tile-front" d="M68 58 84 50 84 68 68 76zM98 39 116 30 116 67 98 76z" />
          <path className="start-tile-top" d="M52 50 68 42 84 50 68 58zM80 30 98 21 116 30 98 39z" />
        </svg>
      )}
    </span>
  );
}
