// "Find a city" in the Location group: a field that lists the cities whose name starts with, or contains, what is typed
// (city_search.ts), and the "Pick on map" button beside it. Picking a city gives its latitude, longitude and time zone to the
// group, which fills the three fields. The list comes with the app; nothing is looked up online.
import { useId, useState, type KeyboardEvent } from "react";
import { messages } from "../messages";
import { findCities, SEARCH_FROM_LETTERS, type City, type FoundCity } from "./city_search";
import { utcOffsetText } from "./site_location";

interface CitySearchProps {
  /** The list; null until the service has handed it over. */
  cities: readonly City[] | null;
  /** The list could not be read. */
  citiesFailed: boolean;
  /** Called when the field takes the focus: the list is asked for once, then. */
  onNeedCities: () => void;
  onPick: (city: City) => void;
  onOpenMap: () => void;
  disabled: boolean;
}

/** "Seres (Serres), Greece · UTC+2": the other name only when it is what the text matched. */
function resultText({ city, matchedOtherName }: FoundCity): string {
  return messages.cityResult(city.name, matchedOtherName, city.country, utcOffsetText(city.timeZone));
}

export function CitySearch({ cities, citiesFailed, onNeedCities, onPick, onOpenMap, disabled }: CitySearchProps) {
  const [text, setText] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [listOpen, setListOpen] = useState(false);
  const fieldId = useId(), listId = useId();
  const asksForCities = text.trim().length >= SEARCH_FROM_LETTERS;
  const found = cities === null ? [] : findCities(cities, text);
  const shownIndex = Math.min(activeIndex, found.length - 1);

  // What the field says under itself when it has no city to list.
  let status: string | null = null;
  if (asksForCities && listOpen) {
    if (citiesFailed) status = messages.cityListFailed;
    else if (cities === null) status = messages.cityListLoading;
    else if (found.length === 0) status = messages.noCityFound;
  }

  const pick = (city: City) => {
    onPick(city);
    setText("");
    setListOpen(false);
  };
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Escape" && listOpen && text !== "") {
      // Escape first empties the search; a second one reaches the window the field is in.
      event.stopPropagation();
      setText("");
      return;
    }
    if (found.length === 0) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActiveIndex((shownIndex + step + found.length) % found.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      pick(found[shownIndex].city);
    }
  };
  const listShown = listOpen && found.length > 0;

  return (
    <div className="city-search">
      <label htmlFor={fieldId}>{messages.findCity}</label>
      <div className="city-search-row">
        <div className="city-search-field">
          <input id={fieldId} type="text" role="combobox" aria-label={messages.findCity} autoComplete="off" spellCheck={false} value={text} disabled={disabled}
                 placeholder={messages.findCityPlaceholder} aria-expanded={listShown} aria-controls={listId} aria-autocomplete="list"
                 aria-activedescendant={listShown ? `${listId}-${shownIndex}` : undefined}
                 onFocus={() => { onNeedCities(); setListOpen(true); }} onBlur={() => setListOpen(false)}
                 onChange={(event) => { setText(event.target.value); setActiveIndex(0); setListOpen(true); }} onKeyDown={onKeyDown} />
          <ul id={listId} role="listbox" aria-label={messages.citiesFound} className="city-search-results" hidden={!listShown}>
            {listShown && found.map((result, index) => (
              // The pointer picks on mouse down, before the field loses the focus and the list closes.
              <li key={`${result.city.name}|${result.city.country}|${result.city.latitude}|${result.city.longitude}`} id={`${listId}-${index}`}
                  role="option" aria-selected={index === shownIndex} className={index === shownIndex ? "city-search-active" : undefined}
                  onMouseDown={(event) => { event.preventDefault(); pick(result.city); }} onMouseEnter={() => setActiveIndex(index)}>
                {resultText(result)}
              </li>
            ))}
          </ul>
        </div>
        <button type="button" className="secondary-button city-search-map-button" disabled={disabled} onClick={onOpenMap}>{messages.pickOnMap}</button>
      </div>
      <p className="setting-note" role="status">{status}</p>
    </div>
  );
}
