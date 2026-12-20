// The city list and the world outline of the Location group, asked from the service the first time the city search or the map
// is used, then kept while the project is open. Both are files that come with the app (the service's package): no network.
import { useCallback, useMemo, useRef, useState } from "react";
import { getCities, getWorldOutline } from "../api_client/client";
import { citiesFromRows, type City } from "../settings_form/city_search";

export interface LocationPlaces {
  /** Null until asked for and here. */
  cities: readonly City[] | null;
  citiesFailed: boolean;
  outline: readonly (readonly number[])[] | null;
  outlineFailed: boolean;
  askForCities: () => void;
  askForOutline: () => void;
}

export function useLocationPlaces(token: string): LocationPlaces {
  const [cities, setCities] = useState<readonly City[] | null>(null);
  const [citiesFailed, setCitiesFailed] = useState(false);
  const [outline, setOutline] = useState<readonly (readonly number[])[] | null>(null);
  const [outlineFailed, setOutlineFailed] = useState(false);
  // Asked once each; a failed request can be asked again.
  const asked = useRef({ cities: false, outline: false });

  const askForCities = useCallback(() => {
    if (asked.current.cities) return;
    asked.current.cities = true;
    setCitiesFailed(false);
    getCities(token).then((reply) => setCities(citiesFromRows(reply.cities))).catch(() => {
      asked.current.cities = false;
      setCitiesFailed(true);
    });
  }, [token]);
  const askForOutline = useCallback(() => {
    if (asked.current.outline) return;
    asked.current.outline = true;
    setOutlineFailed(false);
    getWorldOutline(token).then((reply) => setOutline(reply.rings)).catch(() => {
      asked.current.outline = false;
      setOutlineFailed(true);
    });
  }, [token]);
  return useMemo(() => ({ cities, citiesFailed, outline, outlineFailed, askForCities, askForOutline }),
                 [cities, citiesFailed, outline, outlineFailed, askForCities, askForOutline]);
}
